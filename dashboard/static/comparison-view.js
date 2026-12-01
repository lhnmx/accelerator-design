/* Pure comparison formatting: missing measurements never become zero. */
(function(root) {
  'use strict';
  const methodNames={'sweep':'Sweep','single-agent':'Single-agent','four-agent':'Four-agent','scripted':'Scripted'};
  const goalNames={'min-latency':'Minimum cycles','min-area':'Minimum cells','min-delay':'Minimum cycles × depth','balanced':'Minimum cycles × cells'};
  const number=(value)=>Number(value).toLocaleString('en-US',{maximumFractionDigits:2});
  function stats(value) {
    if (value?.median == null) return '—';
    return `${number(value.median)} [${number(value.min)}, ${number(value.max)}]`;
  }
  function constraints(value) {
    const limits=[];
    if(value?.target_latency != null)limits.push(`cycles ≤ ${number(value.target_latency)}`);
    let cells=value?.alpha == null ? null : `${number(value.alpha)} × baseline`;
    if(cells && !Number.isInteger(value.alpha))cells=`ceil(${cells})`;
    if(value?.target_area != null)cells=cells ? `min(${number(value.target_area)}, ${cells})` : number(value.target_area);
    if(cells)limits.push(`cells ≤ ${cells}`);
    return limits.join(' · ') || 'Constraints unavailable';
  }
  function rows(report) {
    const order={'sweep':0,'single-agent':1,'four-agent':2,'scripted':3};
    return [...(report.rows || [])].sort((a,b)=>String(a.goal??'').localeCompare(String(b.goal??'')) || a.length-b.length || (order[a.method]??9)-(order[b.method]??9)).map(row=>({
      method:methodNames[row.method] || row.method,length:row.length,
      goal:goalNames[row.goal] || row.goal,constraints:constraints(row.constraints),valid:`${row.heldout_valid} / ${row.scheduled}`,
      objective:stats(row.objective),cycles:stats(row.latency),cells:stats(row.resources),
      cost:row.estimated_cost_usd?.median == null ? '—' : '$'+row.estimated_cost_usd.median.toFixed(4),
      statuses:Object.entries(row.run_statuses || {}).map(([status,count])=>`${status}: ${count}`).join(', ')
    }));
  }
  function model(identity) {
    if (identity?.status === 'not_applicable') return 'No model requests recorded';
    const ids=(identity?.reported_model_ids || []).join(', ');
    if (identity?.status === 'verified') return ids;
    if (identity?.status === 'mixed') return `Mixed reported models: ${ids}`;
    return `Reported model identity unavailable${ids ? ' (known: '+ids+')' : ''}`;
  }
  function evidence(report) {
    if (report.evidence_source === 'published_summary') return {
      complete:false, completion:'Published summary · included with the repository',
      integrity:'Raw experiment artifacts have not been reverified by this view.',
      settings:'Counts and measurements are taken from the committed report.'};
    return {complete:report.complete_heldout,
      completion:report.complete_heldout ? 'Held-out evaluation complete' : 'Partial held-out evaluation · all scheduled runs remain counted',
      integrity:report.heldout_integrity === 'verified' ? 'Saved outcome digest verified.' : 'Legacy outcomes have no original content digest.',
      settings:report.heldout_settings_verified ? 'Measured test settings verified for passing outcomes.' : 'Complete measured test-setting verification is unavailable.'};
  }
  if (typeof module !== 'undefined' && module.exports) module.exports={rows,stats,model,evidence,constraints};
  else root.ComparisonView={rows,stats,model,evidence,constraints};
})(typeof window !== 'undefined' ? window : globalThis);
