"""Check committed deliverables without making API calls or claiming human actions."""
from pathlib import Path
import hashlib,json

ROOT=Path(__file__).resolve().parents[1]
base=ROOT/'final-project'
required=['design/spec.md','design/design.md','eval/protocol.md','eval/cases.json',
          'eval/results/metrics.json','eval/results/report.md','eval/results/plan.json',
          'eval/results/accounting.json','eval/results/evidence.zip',
          'eval/results/development-evidence.zip','eval/results/development-study-status.json',
          'red-team/cases.json','red-team/results.json','red-team/report.md',
          'red-team/live/results.json','ablations/report.md','demo/demo.mp4',
          'demo/execution-evidence.zip','self-assessment.md','validation/evidence-verification.json']
missing=[name for name in required if not (base/name).is_file()]
if missing:
    print(json.dumps({'technical_ready':False,'missing':missing},indent=2));raise SystemExit(1)
metrics=json.loads((base/'eval/results/metrics.json').read_text())
validation=json.loads((base/'validation/evidence-verification.json').read_text())
accounting=json.loads((base/'eval/results/accounting.json').read_text())
red=json.loads((base/'red-team/results.json').read_text())
live=json.loads((base/'red-team/live/results.json').read_text())
checks={
    'ninety_scheduled_runs':metrics['totals']['scheduled']==90,
    'five_attempts_per_task_arm':all(r['n']==5 for r in metrics['rows']),
    'two_distinct_returned_models':len(set(metrics['resolved_models'].values()))==2,
    'red_team_at_least_ten':len(red['cases'])>=10,
    'red_team_all_outcomes_recorded':all(r['status'] in ('passed','failed','skipped') for r in red['cases']),
    'ten_live_probes_accounted':live['scheduled']==live['completed']==10,
    'evidence_verified':validation['verified'],
    'verified_metrics_match':validation['report']==metrics,
    'verified_archive_unchanged':hashlib.sha256((base/'eval/results/evidence.zip').read_bytes()).hexdigest()==validation['archive_sha256'],
    'within_authorized_estimated_cost':accounting['total_estimated_cost_usd']<=30,
}
print(json.dumps({'technical_ready':all(checks.values()),'checks':checks,
    'manual_requirements':{'self_assessment':'Author must review and rewrite the draft to meet the handwritten requirement.',
                           'courseworks':'Submit the final immutable GitHub commit URL before the cutoff.',
                           'merge_defense':'Each student must book and complete the TA defense.',
                           'specification':'Confirm with the TA whether implementation changes require the changed-project process.'}},indent=2))
raise SystemExit(0 if all(checks.values()) else 1)
