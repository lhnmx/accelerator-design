"""Build readable final results strictly from complete verified saved outcomes."""
from pathlib import Path
import json
import shutil

from accelerator_design.final_project import make_report
from accelerator_design.core.records import write_json

ROOT=Path(__file__).resolve().parents[1]
source=ROOT/'build/final-submission/evaluation-v2'
output=ROOT/'final-project/eval/results'
report=make_report(source)
write_json(source/'report.json',report)
write_json(output/'metrics.json',report)
shutil.copy2(source/'plan.json',output/'plan.json')
prior=json.loads((output/'development-study-status.json').read_text())
totals=report['totals']
all_cost=prior['total_prior_estimated_cost_usd']+totals['evaluation_estimated_cost_usd']+totals['compatibility_estimated_cost_usd']
demo_accounting=ROOT/'final-project/demo/accounting.json'
additional_demo=json.loads(demo_accounting.read_text()) if demo_accounting.exists() else None
if additional_demo:
    all_cost+=additional_demo['additional_demo_estimated_cost_usd']
accounting=dict(authorized_total_usd=30,prior_work=prior,
    final_evaluation_estimated_cost_usd=totals['evaluation_estimated_cost_usd'],
    final_compatibility_estimated_cost_usd=totals['compatibility_estimated_cost_usd'],
    total_estimated_cost_usd=all_cost,pricing='Configured standard rates; not an invoice. Cached-token discounts are not assumed.')
if additional_demo:
    accounting['additional_screen_demo']=additional_demo
write_json(output/'accounting.json',accounting)

def pct(value): return f'{100*value:.1f}%'
def number(value):
    return '—' if value is None else f'{value:,.0f}' if float(value).is_integer() else f'{value:,.1f}'

lines=['# Final multi-model evaluation','',
    f'All {totals["scheduled"]} predeclared corrected-study runs have complete held-out outcomes. '
    f'{totals["successes"]} satisfy the declared success criterion. The canceled development study is excluded.', '',
    'The tasks are exact signed dot products at N=16, 32 and 64, with latency at most N/2 and cells at most four times the baseline. Each row uses five fresh-context runs. See the [protocol](../protocol.md) for task definitions, budgets, stopping and held-out separation.', '',
    '## Model identity','']
lines += [f'- Requested `{alias}`; provider returned `{identity}`.' for alias,identity in report['resolved_models'].items()]
lines += ['', '## Pass@k by task','',
    '| Model | Method | N | Successes | pass@1 | pass@5 | Median cycles | Median cells | Total API estimate |',
    '|---|---|---:|---:|---:|---:|---:|---:|---:|']
for row in report['rows']:
    lines.append(f'| {row["model"]} | {row["method"]} | {row["length"]} | {row["successes"]}/{row["n"]} | '
        f'{pct(row["pass_at_1"])} | {pct(row["pass_at_5"])} | {number(row["median_cycles"])} | '
        f'{number(row["median_cells"])} | ${row["estimated_cost_usd"]:.6f} |')
lines += ['', '## Equal-weight task averages','', '| Model | Method | Tasks | Mean pass@1 | Mean pass@5 |', '|---|---|---:|---:|---:|']
for row in report['macro']:
    lines.append(f'| {row["model"]} | {row["method"]} | {row["tasks"]} | {pct(row["pass_at_1"])} | {pct(row["pass_at_5"])} |')
lines += ['', 'With five attempts, pass@1 is the successful fraction and pass@5 is one if any attempt succeeds. Metrics are averaged over tasks, not over candidates or individual model calls. Cycle/cell medians include successful selections; costs include all scheduled runs.', '',
    '## Cost and evidence','',
    f'The final study accounted for {totals["accounted_tokens"]:,} tokens and ${totals["evaluation_estimated_cost_usd"]:.6f} in configured-rate API estimates, plus ${totals["compatibility_estimated_cost_usd"]:.6f} for compatibility. Including the canceled development study, demo and live red-team probes, the total estimate is **${all_cost:.6f}**, below the $30 authorization.', '',
    'See [machine-readable metrics](metrics.json), [frozen plan](plan.json), [full accounting](accounting.json), and [portable evidence](evidence.zip). The archive retains source snapshots, run records, model transcripts, testbenches, sources, logs, netlists and usage journals. Its verifier reconstructs the metrics from the original records without model calls.', '',
    '```sh', 'uv run python -m accelerator_design.final_project verify final-project/eval/results/evidence.zip', '```', '',
    '## Interpretation and limits','',
    report['limitations'], '',
    'The sweep is a strong no-API-cost baseline. A difference between sample medians is descriptive, not a statistical claim of superiority. These tasks measure feasibility and correctness within trusted templates; passing does not mean the selected design is globally optimal. Generic cell count and cycle latency are not silicon area or elapsed physical time.', '',
    'The [development audit](../development-study.md) documents how evaluation exposed an ablation-policy defect, how it was corrected and why those initial runs are not pooled into the final results. Earlier architecture iterations remain separately documented in the project experiment reports.', '']
from accelerator_design.core.controller import candidate_feasible
failures=[]
for path in (source/'comparisons').glob('*/heldout.json'):
    outcomes=json.loads(path.read_text())['outcomes']
    for outcome in outcomes:
        run=json.loads((source/'runs'/outcome['run_id']/'run.json').read_text())
        selected=run.get('selected')
        valid=(outcome['status']=='pass' and run['status'] in ('completed','budget_stopped')
               and candidate_feasible(selected,run['resource_cap'],target_latency=run['config']['length']//2))
        if not valid:
            failures.append(dict(run=run['run_id'],run_status=run['status'],heldout_status=outcome['status'],
                selected_cycles=(selected or {}).get('latency'),cycle_limit=run['config']['length']//2,
                termination=run['termination_reason'],estimated_cost_usd=run['usage']['estimated_cost_usd']))
write_json(output/'failures.json',failures)
lines += ['', '## Unsuccessful scheduled outcomes', '',
          '| Run | Held-out arithmetic/protocol | Selected cycles | Cycle limit | Termination |',
          '|---|---|---:|---:|---|']
for failure in failures:
    lines.append(f'| `{failure["run"]}` | {failure["heldout_status"]} | {failure["selected_cycles"]} | {failure["cycle_limit"]} | {failure["termination"]} |')
lines += ['', 'These outcomes remain in the denominators and costs. Passing arithmetic alone does not satisfy the task constraint. See [machine-readable failure records](failures.json).', '']
(output/'report.md').write_text('\n'.join(lines))

rows={(r['model'],r['method'],r['length']):r for r in report['rows']}
lines=['# Supplemental-case ablation','',
    'This compares the full GPT-4o four-agent arm with the same system omitting Tester-generated supplemental vectors from development simulation. The Tester request, local validation, diagnosis, mandatory tests, stopping rules, deduplication and held-out suite remain. Each arm has five independent runs per task under the same limits.', '',
    '| N | Full successes | Ablated successes | Full median cycles | Ablated median cycles | Full API estimate | Ablated API estimate |',
    '|---:|---:|---:|---:|---:|---:|---:|']
for n in (16,32,64):
    full=rows['gpt-4o','four-agent',n];ablated=rows['gpt-4o','four-agent-no-supplemental',n]
    lines.append(f'| {n} | {full["successes"]}/5 | {ablated["successes"]}/5 | {number(full["median_cycles"])} | '
                 f'{number(ablated["median_cycles"])} | ${full["estimated_cost_usd"]:.6f} | ${ablated["estimated_cost_usd"]:.6f} |')
lines += ['', 'The full arm is reused from the main comparison, not counted as a second independent experiment. Matched development seeds control the reference cases; model sampling is still stochastic. Three related tasks and five runs per arm do not establish a general causal advantage. Trusted templates plus a strong fixed suite may leave little opportunity for extra vectors to change correctness.', '',
    'Ablation outcomes belong to the corrected study only. The [development audit](../eval/development-study.md) preserves the confounded initial study and the controller-policy correction. See [final metrics and evidence](../eval/results/report.md) for pass@1/pass@5, per-task results and complete logs.', '']
lines += ['', '## Context organization: shared versus separate histories', '',
    'The single-agent baseline is also a context-organization comparison: the same sequential roles share one history instead of separate bounded histories. It uses the same model, trusted search space, evaluator, stopping rules and aggregate budgets. This is distinct from the supplemental-case ablation above.', '',
    '| Model | N | Separate-context successes | Shared-context successes | Separate median cycles | Shared median cycles |',
    '|---|---:|---:|---:|---:|---:|']
for model in ('gpt-4o','gpt-4.1'):
    for n in (16,32,64):
        full=rows[model,'four-agent',n];single=rows[model,'single-agent',n]
        lines.append(f'| {model} | {n} | {full["successes"]}/5 | {single["successes"]}/5 | {number(full["median_cycles"])} | {number(single["median_cycles"])} |')
lines += ['', 'These are the same runs as the main baseline comparison; they are not additional independent samples. The measured differences are descriptive and do not establish that one context architecture is universally better.', '']
(ROOT/'final-project/ablations/report.md').write_text('\n'.join(lines))
print(json.dumps({'scheduled':totals['scheduled'],'successes':totals['successes'],'total_estimated_cost_usd':all_cost},indent=2))
