"""Frozen multi-model final evaluation, portable evidence and pass@k reporting.

Use ``python -m accelerator_design.final_project --help``. No API calls occur
unless the explicit ``run`` command is used. Existing attempts are never retried.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor
import multiprocessing
from collections import defaultdict
from dataclasses import asdict
import hashlib
import json
import math
from pathlib import Path
import secrets
import shutil
import statistics
import tempfile
import zipfile

from .cli import parser as run_parser, execute_run, evaluation_config
from .core.controller import now, candidate_feasible
from .core.llm import BudgetTracker, LLMService
from .core.provenance import implementation_identity
from .core.records import digest, write_json, write_json_exclusive
from .experiments import freeze_manifest, heldout, summarize, verify_run

MODELS = {'gpt-4o': (2.5, 10.0), 'gpt-4.1': (2.0, 8.0)}
PER_RUN_CAP = 0.30


def pass_at_k(n, c, k):
    """Unbiased estimator for n exchangeable attempts, c successes, k draws."""
    if any(type(x) is not int for x in (n, c, k)) or not 0 <= c <= n or not 1 <= k <= n:
        raise ValueError('Require integer 0 <= c <= n and 1 <= k <= n')
    return 1.0 - (math.comb(n-c, k) / math.comb(n, k) if n-c >= k else 0.0)


def arguments(model, length, seed):
    rates = MODELS.get(model, (2.5, 10.0))
    return run_parser().parse_args([
        'run', '--team', 'final-project', '--length', str(length), '--seed', str(seed),
        '--candidates', '6', '--min-candidates', '3', '--patience', '3',
        '--goal', 'min-latency', '--target-latency', str(length//2), '--alpha', '4',
        '--tokens', '150000', '--dollars-per-run', str(PER_RUN_CAP),
        '--input-usd-per-million', str(rates[0]), '--output-usd-per-million', str(rates[1]),
        '--wall-seconds', '300', '--live', '--provider', 'openai', '--model', model,
        '--response-format', 'json_schema'])


def prepare(root, prior_cost=0.0):
    root = Path(root).resolve()
    if not math.isfinite(prior_cost) or prior_cost < 0 or prior_cost+75*PER_RUN_CAP+0.2 > 30:
        raise ValueError("Prior spending plus new reserved caps exceeds $30")
    schedule = []
    for rep in range(5):
        for length in (16, 32, 64):
            arms = [('gpt-4o', 'four-agent'), ('gpt-4o', 'single-agent'),
                    ('gpt-4o', 'four-agent-no-supplemental'),
                    ('gpt-4.1', 'four-agent'), ('gpt-4.1', 'single-agent'), ('none', 'sweep')]
            arms = arms[rep % len(arms):] + arms[:rep % len(arms)]
            for model, method in arms:
                schedule.append(dict(id=f'{model}-n{length}-r{rep}-{method}', model=model,
                    method=method, length=length, repetition=rep, seed=62000+rep,
                    group=f'{model}-n{length}'))
    plan = dict(schema=1, created_at=now(), implementation=implementation_identity(),
        schedule=schedule, parallel_workers=3, models={m:dict(input_usd_per_million=p[0], output_usd_per_million=p[1])
                                  for m,p in MODELS.items()},
        run_cap_usd=PER_RUN_CAP, compatibility_cap_per_model_usd=0.10,
        authorized_total_usd=30, prior_spend_reserved_usd=prior_cost, maximum_eval_and_compatibility_usd=75*PER_RUN_CAP+0.2,
        success='Frozen feasible selection passes held-out; completed or budget_stopped run; latency <= N/2; cells <= 4*baseline.',
        settings={m:{k:str(v) if isinstance(v,Path) else v for k,v in vars(arguments(m,16,62000)).items()}
                  for m in MODELS},
        heldout_policy='Generate one common fresh seed only after ALL model and sweep selections are frozen.')
    plan['digest'] = digest(plan)
    write_json_exclusive(root/'plan.json', plan)
    source = root/'source'/'accelerator_design'
    shutil.copytree(Path(__file__).parent, source, ignore=shutil.ignore_patterns('__pycache__'))
    return plan


def read_plan(root):
    plan = json.loads((Path(root)/'plan.json').read_text())
    unsigned = dict(plan); claimed = unsigned.pop('digest')
    if digest(unsigned) != claimed:
        raise ValueError('Final evaluation plan integrity failure')
    return plan


def compatibility(root, plan):
    for model, rates in MODELS.items():
        directory = root/'compatibility'/model
        saved = directory/'result.json'
        if saved.exists():
            if not json.loads(saved.read_text()).get('compatible'):
                raise ValueError('Compatibility failed; do not automatically retry a paid request')
            continue
        write_json_exclusive(directory/'claim.json', {'started_at':now(), 'model':model})
        tracker = BudgetTracker(10000, 0.10, rates)
        tracker.bind_journal(directory/'usage.json')
        service = LLMService(tracker, model, transcript_path=directory/'model_calls.jsonl')
        result = dict(model=model, compatible=False)
        try:
            reply = service.complete('compatibility', [dict(role='user',content='Reply with JSON {"ok":true}.')],
                max_completion_tokens=64, response_schema={'name':'compatibility','strict':True,'schema':{
                    'type':'object','properties':{'ok':{'type':'boolean'}},'required':['ok'],'additionalProperties':False}})
            result['compatible'] = reply.finish_reason == 'stop' and json.loads(reply.content) == {'ok':True}
            result['resolved_model'] = tracker.records[-1].resolved_model
        finally:
            result['usage'] = tracker.to_dict()
            write_json(saved,result)
            service.close()
        if not result['compatible'] or not result.get('resolved_model'):
            raise ValueError('Model compatibility failed: '+model)
        print(json.dumps({'compatibility':model,'resolved_model':result['resolved_model']}), flush=True)


def execute_scheduled(root, spec, implementation):
    path = root/'runs'/spec['id']
    if (path/'run.json').exists():
        outcome = json.loads((path/'run.json').read_text()); verify_run(outcome)
    else:
        write_json_exclusive(root/'claims'/(spec['id']+'.json'), dict(spec, started_at=now()))
        args = arguments(spec['model'],spec['length'],spec['seed'])
        outcome = execute_run(args,path,spec['method'],spec['length'],spec['seed'],
                              expected_implementation=implementation)
    if spec['model'] != 'none':
        expected = json.loads((root/'compatibility'/spec['model']/'result.json').read_text())['resolved_model']
        if any(record.get('resolved_model') not in (None,expected) for record in outcome['usage']['records']):
            raise ValueError('Provider model identity drift; stop without replacing outcomes')
    if outcome['status'] in ('infrastructure_failed','setup_failed') or outcome['usage'].get('blocked'):
        raise ValueError('Infrastructure or uncertain-usage stop; inspect '+spec['id'])
    return dict(run=spec['id'],status=outcome['status'],cost=outcome['usage']['estimated_cost_usd'],
                selected_latency=(outcome.get('selected') or {}).get('latency'))


def run(root):
    from dotenv import load_dotenv
    load_dotenv(Path.cwd()/'.env')
    root = Path(root).resolve()
    plan = read_plan(root)
    if implementation_identity() != plan['implementation']:
        raise ValueError('Source changed after protocol freeze; refuse to run')
    # The sum of all predeclared per-run caps is reserved even across restarts.
    if sum(s['model'] != 'none' for s in plan['schedule'])*PER_RUN_CAP+0.2+plan.get('prior_spend_reserved_usd',0) > plan['authorized_total_usd']:
        raise ValueError('Predeclared run caps exceed authorization')
    compatibility(root, plan)
    # Separate processes keep subprocess resource limits away from worker threads.
    # Submit only three predeclared attempts at a time; stop admission on failure.
    with ProcessPoolExecutor(max_workers=plan['parallel_workers'],
                             mp_context=multiprocessing.get_context('spawn')) as pool:
        for start in range(0,len(plan['schedule']),plan['parallel_workers']):
            batch=plan['schedule'][start:start+plan['parallel_workers']]
            futures=[pool.submit(execute_scheduled,root,spec,plan['implementation']) for spec in batch]
            for offset,future in enumerate(futures):
                outcome=future.result()
                print(json.dumps(dict(outcome,finished=start+offset+1,scheduled=len(plan['schedule']))),flush=True)
    groups = defaultdict(list)
    for spec in plan['schedule']:
        groups[spec['group']].append(spec)
    for name, specs in groups.items():
        directory = root/'comparisons'/name
        manifest = directory/'selection_manifest.json'
        if not manifest.exists():
            freeze_manifest(directory,[root/'runs'/s['id']/'run.json' for s in specs],
                            [dict(method=s['method'],length=s['length']) for s in specs])
    seed_path = root/'heldout_seed.json'
    if not seed_path.exists():
        seed = secrets.randbits(63)
        while seed in range(62000,62005): seed = secrets.randbits(63)
        write_json_exclusive(seed_path, {'seed':seed,'created_after_all_selections_frozen':now()})
    seed = json.loads(seed_path.read_text())['seed']
    for name,specs in groups.items():
        directory = root/'comparisons'/name
        if not (directory/'heldout.json').exists():
            heldout(directory/'selection_manifest.json',
                    evaluation_config(arguments(specs[0]['model'],specs[0]['length'],62000)),seed)
        result = summarize(directory/'selection_manifest.json',directory/'heldout.json')
        if not result['complete_heldout']:
            raise ValueError('Interrupted held-out evaluation is preserved; no automatic rerun')
        write_json(directory/'summary.json',result)
    report = make_report(root)
    write_json(root/'report.json',report)
    print(json.dumps(report,indent=2),flush=True)


def make_report(root):
    root = Path(root).resolve()
    plan = read_plan(root)
    groups = defaultdict(list)
    summaries = {}
    identities={}
    compatibility_cost=0
    for model in sorted({s['model'] for s in plan['schedule']} - {'none'}):
        check=json.loads((root/'compatibility'/model/'result.json').read_text())
        if not check.get('compatible') or not check.get('resolved_model'):
            raise ValueError('Missing successful model compatibility evidence')
        identities[model]=check['resolved_model']
        compatibility_cost+=check['usage']['estimated_cost_usd']
    if len(set(identities.values()))!=len(identities):
        raise ValueError('Requested models resolved to the same provider model')
    for spec in plan['schedule']:
        path = root/'runs'/spec['id']/'run.json'
        value = json.loads(path.read_text()); verify_run(value)
        if (value['config']['method'],value['config']['length']) != (spec['method'],spec['length']):
            raise ValueError('Run contradicts planned identity')
        if value['implementation'] != plan['implementation'] or value['evaluation_settings']['seed'] != spec['seed']:
            raise ValueError('Run contradicts frozen source or development seed')
        config=value['config']
        expected={'candidate_limit':6,'min_candidates':3,'patience':3,'alpha':4.0,
                  'wall_seconds':300,'model_timeout':60,'goal':'min-latency',
                  'target_latency':spec['length']//2,'target_area':None,'prompt':None}
        if any(config.get(k)!=v for k,v in expected.items()):
            raise ValueError('Run contradicts predeclared search policy')
        if spec['model']!='none':
            settings=value['inference_settings']
            if (settings['model']!=spec['model'] or settings['dollars']!=plan['run_cap_usd']
                    or settings['tokens']!=150000):
                raise ValueError('Run contradicts planned inference settings')
        groups[(spec['model'],spec['method'],spec['length'])].append((spec,value))
    for name in {s['group'] for s in plan['schedule']}:
        directory = root/'comparisons'/name
        manifest = json.loads((directory/'selection_manifest.json').read_text())
        expected = {s['id'] for s in plan['schedule'] if s['group'] == name}
        if {Path(e['run']).parent.name for e in manifest['runs']} != expected or len(manifest['runs']) != len(expected):
            raise ValueError('Manifest does not contain exactly the scheduled runs')
        mapping = {e['run']:root/'runs'/Path(e['run']).parent.name/'run.json' for e in manifest['runs']}
        report = summarize(directory/'selection_manifest.json',directory/'heldout.json',run_paths=mapping)
        if (not report['complete_heldout'] or report['heldout_integrity'] != 'verified'
                or not report['heldout_settings_verified']):
            raise ValueError('Incomplete or unverified held-out evidence')
        model=next(s['model'] for s in plan['schedule'] if s['group']==name)
        if model!='none' and (report['reported_model_identity']['status']!='verified'
                or report['reported_model_identity']['reported_model_ids']!=[identities[model]]):
            raise ValueError('Comparison model identity contradicts compatibility evidence')
        summaries[name] = json.loads((directory/'heldout.json').read_text())
    rows=[]
    for (model,method,length),runs in sorted(groups.items()):
        valid=[]
        for spec,value in runs:
            outcomes={o['run_id']:o for o in summaries[spec['group']]['outcomes']}
            selected=value.get('selected')
            success=(outcomes[value['run_id']]['status']=='pass'
                     and value['status'] in ('completed','budget_stopped')
                     and candidate_feasible(selected,value['resource_cap'],target_latency=length//2))
            if success: valid.append(value)
        n,c=len(runs),len(valid)
        rows.append(dict(model=model,method=method,length=length,n=n,successes=c,
            pass_at_1=pass_at_k(n,c,1),pass_at_5=pass_at_k(n,c,5),
            median_cycles=statistics.median(v['selected']['latency'] for v in valid) if valid else None,
            median_cells=statistics.median(v['selected']['resources'] for v in valid) if valid else None,
            estimated_cost_usd=sum(v['usage']['estimated_cost_usd'] for _,v in runs),
            tokens=sum(v['usage']['accounted_tokens'] for _,v in runs)))
    macros=[]
    for model,method in sorted({(r['model'],r['method']) for r in rows}):
        subset=[r for r in rows if (r['model'],r['method'])==(model,method)]
        macros.append(dict(model=model,method=method,tasks=len(subset),
            pass_at_1=statistics.mean(r['pass_at_1'] for r in subset),
            pass_at_5=statistics.mean(r['pass_at_5'] for r in subset)))
    return dict(schema=1,plan_digest=plan['digest'],rows=rows,macro=macros,
        resolved_models=identities,
        totals=dict(scheduled=sum(r['n'] for r in rows),successes=sum(r['successes'] for r in rows),
            evaluation_estimated_cost_usd=sum(r['estimated_cost_usd'] for r in rows),
            compatibility_estimated_cost_usd=compatibility_cost,
            accounted_tokens=sum(r['tokens'] for r in rows)),
        limitations='Three related dot-product tasks; five samples per task. pass@5 is saturated by any success. No physical timing, area, or general agent superiority claim.')


def safe_path(root, relative):
    target=(root/relative).resolve()
    if not target.is_relative_to(root.resolve()):
        raise ValueError('Unsafe evidence path')
    return target


def export(root, destination):
    root=Path(root).resolve(); destination=Path(destination)
    report=make_report(root)
    files={}
    allowed={'.json','.jsonl','.log','.sv','.ys','.py','.md','.txt'}
    for path in sorted(root.rglob('*')):
        if path.is_file() and not path.is_symlink() and path.suffix in allowed and '__pycache__' not in path.parts:
            files[path.relative_to(root).as_posix()]=hashlib.sha256(path.read_bytes()).hexdigest()
    index=dict(schema=1,files=files,original_root=str(root),report=report,
               exclusions=['compiled simulation.vvp files','Python bytecode'])
    index['digest']=digest(index)
    destination.parent.mkdir(parents=True,exist_ok=True)
    with zipfile.ZipFile(destination,'x',compression=zipfile.ZIP_DEFLATED,compresslevel=9) as archive:
        for relative in files: archive.write(root/relative,relative)
        archive.writestr('evidence-index.json',json.dumps(index,sort_keys=True,indent=2)+'\n')
    return dict(archive=str(destination),bytes=destination.stat().st_size,files=len(files))


def verify_bundle(archive_path):
    with zipfile.ZipFile(archive_path) as archive, tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp)
        index=json.loads(archive.read('evidence-index.json'))
        unsigned=dict(index); claimed=unsigned.pop('digest')
        if digest(unsigned)!=claimed: raise ValueError('Bundle index integrity failure')
        names=archive.namelist()
        if len(names)!=len(set(names)) or set(names)!=set(index['files'])|{'evidence-index.json'}:
            raise ValueError('Bundle file inventory mismatch')
        for name,sha in index['files'].items():
            data=archive.read(name)
            if hashlib.sha256(data).hexdigest()!=sha: raise ValueError('Bundle file hash mismatch: '+name)
            target=safe_path(root,name); target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(data)
        report=make_report(root)
        if report!=index['report']: raise ValueError('Bundle summary contradicts raw evidence')
        plan=read_plan(root)
        source=root/'source'/'accelerator_design'
        actual_sources={p.relative_to(source).as_posix():digest(p.read_text()) for p in source.rglob('*.py')}
        if actual_sources!=plan['implementation']['files']:
            raise ValueError('Frozen implementation snapshot mismatch')
        from .core.records import CandidateStore
        from .core.llm import read_usage_journal
        for spec in plan['schedule']:
            directory=root/'runs'/spec['id']
            value=json.loads((directory/'run.json').read_text())
            records=[value['baseline'],value.get('selected')]
            records.extend(a.get('result') for a in value['attempts'])
            for result in filter(None,records):
                relative=Path(result['artifacts']).relative_to(index['original_root'])
                measured=json.loads((safe_path(root,relative)/'result.json').read_text())
                if result!=measured: raise ValueError('Run metrics contradict saved tool result')
                CandidateStore(directory/'candidates').read(result['candidate_hash'])
            if spec['model']!='none':
                if read_usage_journal(directory/'usage.json',value['run_id'])!=value['usage']:
                    raise ValueError('Run usage contradicts durable journal')
        # Check every saved tool result against source, testbench, simulation and netlist.
        from .tools.evaluator import resource_counts
        import re
        checked=0
        for path in root.rglob('result.json'):
            result=json.loads(path.read_text())
            if result.get('status')!='pass' or 'candidate_hash' not in result: continue
            directory=path.parent
            if digest((directory/'candidate.sv').read_text())!=result['candidate_hash']:
                raise ValueError('Candidate source mismatch')
            if digest((directory/'tb.sv').read_text())!=result['suite_hash']:
                raise ValueError('Testbench mismatch')
            matches=re.findall(r'^EVAL_PASS latency=(\d+) interval=(\d+) cases=(\d+)$',
                               (directory/'simulate.log').read_text(),re.M)
            if matches!=[(str(result['latency']),str(result['interval']),str(result['arithmetic_cases']))]:
                raise ValueError('Simulation log contradicts result')
            if result['resources'] is not None:
                counts=resource_counts(json.loads((directory/'netlist.json').read_text()))
                if counts!=result['cell_types'] or sum(counts.values())!=result['resources']:
                    raise ValueError('Netlist contradicts result')
            checked+=1
        return dict(verified=True,files=len(index['files']),hardware_results_checked=checked,report=report)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command',choices=['prepare','run','report','export','verify'])
    parser.add_argument('path',type=Path)
    parser.add_argument('--destination',type=Path)
    parser.add_argument('--prior-cost',type=float,default=0.0)
    args=parser.parse_args()
    if args.command=='prepare': print(json.dumps(prepare(args.path,args.prior_cost),indent=2))
    elif args.command=='run': run(args.path)
    elif args.command=='report': print(json.dumps(make_report(args.path),indent=2))
    elif args.command=='export':
        if args.destination is None: parser.error('export requires --destination')
        print(json.dumps(export(args.path,args.destination),indent=2))
    else: print(json.dumps(verify_bundle(args.path),indent=2))


if __name__=='__main__': main()
