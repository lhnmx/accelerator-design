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
  function rows(report) {
    const order={'sweep':0,'single-agent':1,'four-agent':2,'scripted':3};
    return [...(report.rows || [])].sort((a,b)=>a.length-b.length || (order[a.method]??9)-(order[b.method]??9)).map(row=>({
      method:methodNames[row.method] || row.method,length:row.length,
      goal:goalNames[row.goal] || row.goal,valid:`${row.heldout_valid} / ${row.scheduled}`,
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
  if (typeof module !== 'undefined' && module.exports) module.exports={rows,stats,model};
  else root.ComparisonView={rows,stats,model};
})(typeof window !== 'undefined' ? window : globalThis);
