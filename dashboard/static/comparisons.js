'use strict';
const element=id=>document.getElementById(id);
let requestVersion=0;
function showError(message) {
  element('report').hidden=true;
  element('report-error').hidden=false;
  element('report-error').textContent=message;
}
function render(report) {
  element('report-error').hidden=true;
  element('report').hidden=false;
  const totals=report.totals;
  element('scheduled').textContent=totals.scheduled.toLocaleString();
  element('valid').textContent=`${totals.heldout_valid} / ${totals.scheduled}`;
  element('tokens').textContent=totals.accounted_tokens.toLocaleString();
  element('cost').textContent='$'+totals.estimated_cost_usd.toFixed(4);
  element('requests').textContent=`${totals.requests.toLocaleString()} recorded model requests · configured price estimates`;
  element('completion').textContent=report.complete_heldout ? 'Held-out evaluation complete' : 'Partial held-out evaluation · all scheduled runs remain counted';
  element('completion').className=report.complete_heldout ? 'text-sm font-medium text-emerald-700' : 'text-sm font-medium text-amber-800';
  element('integrity').textContent=report.heldout_integrity === 'verified' ? 'Saved outcome digest verified.' : 'Legacy outcomes have no original content digest.';
  element('settings').textContent=report.heldout_settings_verified ? 'Measured test settings verified for passing outcomes.' : 'Complete measured test-setting verification is unavailable.';
  element('model').textContent=ComparisonView.model(report.reported_model_identity);
  element('run-statuses').textContent=Object.entries(totals.run_statuses).map(([status,count])=>`${status}: ${count}`).join(' · ');
  element('interpretation').textContent=report.interpretation;
  const body=element('comparison-rows');body.replaceChildren();
  for (const row of ComparisonView.rows(report)) {
    const tr=document.createElement('tr');tr.className='border-t border-slate-100';
    for (const key of ['length','method','goal','valid','objective','cycles','cells','cost']) {
      const td=document.createElement('td');td.className='px-3 py-3 whitespace-nowrap';td.textContent=row[key];
      if(key==='valid')td.title=row.statuses;
      tr.appendChild(td);
    }
    body.appendChild(tr);
  }
}
async function loadReport() {
  const id=element('experiment').value;
  if(!id)return;
  const version=++requestVersion;
  element('report').hidden=true;element('report-error').hidden=true;
  element('loading').hidden=false;
  try {
    const response=await fetch('/api/comparison?id='+encodeURIComponent(id));
    const report=await response.json();
    if(version!==requestVersion)return;
    if(!response.ok || report.error)throw new Error(report.error || 'Cannot load comparison');
    render(report);
    const url=new URL(window.location.href);url.searchParams.set('experiment',id);history.replaceState(null,'',url);
  } catch(error) {
    if(version===requestVersion)showError(error.message);
  } finally {
    if(version===requestVersion)element('loading').hidden=true;
  }
}
async function loadExperiments() {
  const previous=element('experiment').value || new URLSearchParams(window.location.search).get('experiment');
  ++requestVersion;
  element('refresh').disabled=true;element('experiment').disabled=true;
  element('report').hidden=true;
  try {
    const response=await fetch('/api/comparisons');const data=await response.json();
    if(!response.ok || data.error)throw new Error(data.error || 'Cannot list comparisons');
    const selector=element('experiment');selector.replaceChildren();
    for(const item of data.comparisons) {
      const option=document.createElement('option');option.value=item.comparison_id;
      option.textContent=item.comparison_id+(item.heldout_available ? '' : ' · outcomes pending');
      selector.appendChild(option);
    }
    if(!data.comparisons.length){showError('No frozen comparisons yet. Completed selections will appear here.');return;}
    if(previous && data.comparisons.some(item=>item.comparison_id===previous))selector.value=previous;
    await loadReport();
  } catch(error) {showError(error.message);}
  finally {element('refresh').disabled=false;element('experiment').disabled=false;}
}
element('experiment').addEventListener('change',loadReport);
element('refresh').addEventListener('click',loadExperiments);
loadExperiments();
