/* Canonical selection/status helpers; historical improvements are not winners. */
(function(root) {
  'use strict';
  function winnerKey(run) {
    const selected=run.selected;
    if (!selected?.candidate_hash) return null;
    if (selected.candidate_hash === run.baseline?.candidate_hash) return 'baseline';
    const attempts=run.attempts || [];
    const matches=attempts.map((a,index)=>({a,index})).filter(({a})=>
      a.result?.status === 'pass' && a.candidate_hash === selected.candidate_hash);
    const exact=matches.find(({a})=> selected.artifacts && a.result.artifacts === selected.artifacts);
    return String((exact || matches[matches.length-1])?.index ?? 'baseline');
  }
  function statusForSelection(active, run, requestedId=null) {
    if (active?.error && requestedId && [active.run_id,active.record_id].includes(requestedId)) return active;
    if (active?.running || !run) return active || {running:false,status:'idle'};
    return {running:false,observing:run.status === 'running',status:run.status,run_id:run.run_id,phase:run.phase,
      phase_detail:run.phase_detail,termination_reason:run.termination_reason,
      error:['run_failed','setup_failed','infrastructure_failed','interrupted'].includes(run.status) ? run.termination_reason : null};
  }
  function shouldPoll(active, run) {
    return Boolean(active?.running || run?.status === 'running');
  }
  function attemptStatus(run, attempt) {
    if (attempt.status === 'duplicate_proposal') return 'Repeated design · skipped';
    if (attempt.result?.status === 'pass') return attempt.feasible ? 'Feasible' : 'Outside constraints';
    return attempt.result?.status || attempt.status || (run.status === 'running' ? 'Pending' : 'Interrupted before evaluation');
  }
  if (typeof module !== 'undefined' && module.exports) module.exports={winnerKey,statusForSelection,attemptStatus,shouldPoll};
  else root.RunView={winnerKey,statusForSelection,attemptStatus,shouldPoll};
})(typeof window !== 'undefined' ? window : globalThis);
