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
  const evidence=ComparisonView.evidence(report);
  element('completion').textContent=evidence.completion;
  element('completion').className=evidence.complete ? 'text-sm font-medium text-emerald-700' : 'text-sm font-medium text-amber-800';
  element('integrity').textContent=evidence.integrity;
  element('settings').textContent=evidence.settings;
  element('model').textContent=ComparisonView.model(report.reported_model_identity);
  element('run-statuses').textContent=Object.entries(totals.run_statuses).map(([status,count])=>`${status}: ${count}`).join(' · ');
  element('interpretation').textContent=report.interpretation;
  const body=element('comparison-rows');body.replaceChildren();
  for (const row of ComparisonView.rows(report)) {
    const tr=document.createElement('tr');tr.className='border-t border-slate-100';
    for (const key of ['length','method','goal','valid','objective','cycles','cells','cost']) {
      const td=document.createElement('td');td.className='px-3 py-3 whitespace-nowrap';td.textContent=row[key];
      if(key==='goal'){
        const limits=document.createElement('div');limits.className='text-[10px] text-slate-500 whitespace-normal max-w-64 mt-1';
        limits.textContent=row.constraints;td.appendChild(limits);
      }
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
  const published=element('experiment').selectedOptions[0]?.dataset.source==='published';
  element('loading').textContent=published ? 'Loading published summary…' : 'Verifying saved evidence…';
  try {
    const response=await fetch((published ? '/api/published-comparison?id=' : '/api/comparison?id=')+encodeURIComponent(id));
    const report=await response.json();
    if(version!==requestVersion)return;
    if(!response.ok || report.error)throw new Error(report.error || 'Cannot load comparison');
    render(report);
    const url=new URL(window.location.href);url.searchParams.set('experiment',id);
    if(published)url.searchParams.set('source','published');else url.searchParams.delete('source');
    history.replaceState(null,'',url);
  } catch(error) {
    if(version===requestVersion)showError(error.message);
  } finally {
    if(version===requestVersion)element('loading').hidden=true;
  }
}
async function loadExperiments() {
  const previous=element('experiment').value || new URLSearchParams(window.location.search).get('experiment');
  const previousSource=element('experiment').selectedOptions[0]?.dataset.source || new URLSearchParams(window.location.search).get('source') || 'local';
  ++requestVersion;
  element('refresh').disabled=true;element('experiment').disabled=true;
  element('report').hidden=true;
  try {
    const lists=await Promise.all(['/api/comparisons','/api/published-comparisons'].map(async endpoint=>{
      const response=await fetch(endpoint);const data=await response.json();
      if(!response.ok || data.error)throw new Error(data.error || 'Cannot list comparisons');
      return data.comparisons;
    }));
    const selector=element('experiment');selector.replaceChildren();
    for(const [index,items] of lists.entries()) {
      const group=document.createElement('optgroup');group.label=index===0 ? 'Local evidence' : 'Published summaries';
      for(const item of items) {
        const option=document.createElement('option');option.value=item.comparison_id;option.dataset.source=index===0 ? 'local' : 'published';
        option.textContent=item.comparison_id+(index===0 && !item.heldout_available ? ' · outcomes pending' : '');
        group.appendChild(option);
      }
      if(items.length)selector.appendChild(group);
    }
    if(!selector.options.length){showError('No comparisons available. Completed selections will appear here.');return;}
    const previousOption=[...selector.options].find(option=>option.value===previous && option.dataset.source===previousSource);
    if(previousOption)previousOption.selected=true;
    await loadReport();
  } catch(error) {showError(error.message);}
  finally {element('refresh').disabled=false;element('experiment').disabled=false;}
}
element('experiment').addEventListener('change',loadReport);
element('refresh').addEventListener('click',loadExperiments);
loadExperiments();
