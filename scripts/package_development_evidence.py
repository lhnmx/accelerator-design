"""Preserve a canceled development study without inventing a final evaluation."""
from pathlib import Path
import hashlib,json,zipfile
from dotenv import dotenv_values
from accelerator_design.experiments import verify_run

root=Path('build/final-submission/evaluation').resolve()
destination=Path('final-project/eval/results/development-evidence.zip')
status=json.loads(Path('build/final-submission/development-study-status.json').read_text())
assert not list(root.rglob('heldout.json'))
runs=list((root/'runs').glob('*/run.json'))
assert len(runs)==status['completed']
for path in runs: verify_run(json.loads(path.read_text()))
secret=(dotenv_values('.env').get('OPENAI_API_KEY') or '').encode()
allowed={'.json','.jsonl','.log','.sv','.ys','.py','.txt','.md'}
index={}
with zipfile.ZipFile(destination,'x',zipfile.ZIP_DEFLATED,compresslevel=9) as archive:
    for path in sorted(root.rglob('*')):
        if not path.is_file() or path.is_symlink() or path.suffix not in allowed or '__pycache__' in path.parts: continue
        data=path.read_bytes()
        if secret and secret in data: raise ValueError('Credential in export: '+str(path))
        name=path.relative_to(root).as_posix()
        index[name]=hashlib.sha256(data).hexdigest();archive.writestr(name,data)
    for name,path in [('coordinator.log',Path('build/final-submission/evaluation.log')),
                      ('study-status.json',Path('build/final-submission/development-study-status.json'))]:
        data=path.read_bytes();index[name]=hashlib.sha256(data).hexdigest();archive.writestr(name,data)
    archive.writestr('sha256.json',json.dumps(index,indent=2)+'\n')
print(json.dumps({'archive':str(destination),'files':len(index),'bytes':destination.stat().st_size}))
