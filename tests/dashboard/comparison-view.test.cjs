const assert=require('node:assert/strict');
const {test}=require('node:test');
const {rows,stats,model,evidence,constraints}=require('../../dashboard/static/comparison-view.js');
test('missing results stay unavailable while zero API cost stays zero',()=>{
  assert.equal(stats(null),'—');
  assert.equal(stats({median:null}),'—');
  assert.equal(stats({median:0,min:0,max:0}),'0 [0, 0]');
  const report={rows:[{length:16,method:'sweep',goal:'min-area',scheduled:3,heldout_valid:0,
    objective:null,latency:null,resources:null,estimated_cost_usd:{median:0},run_statuses:{setup_failed:3}}]};
  const row=rows(report)[0];
  assert.equal(row.valid,'0 / 3');assert.equal(row.cost,'$0.0000');
  assert.equal(row.objective,'—');assert.equal(row.cycles,'—');
  assert.match(row.statuses,/setup_failed: 3/);
});
test('workloads group methods without mutating server evidence',()=>{
  const report={rows:[{length:32,method:'four-agent'},{length:16,method:'four-agent'},
    {length:16,method:'sweep'},{length:16,method:'single-agent'}]};
  const before=JSON.stringify(report);
  assert.deepEqual(rows(report).map(r=>[r.length,r.method]),[
    [16,'Sweep'],[16,'Single-agent'],[16,'Four-agent'],[32,'Four-agent']]);
  assert.equal(JSON.stringify(report),before);
});
test('missing or mixed model evidence is never labeled verified',()=>{
  assert.equal(model({status:'verified',reported_model_ids:['snapshot']}),'snapshot');
  assert.match(model({status:'mixed',reported_model_ids:['one','two']}),/Mixed reported models/);
  assert.match(model({status:'unavailable',reported_model_ids:[]}),/unavailable/);
  assert.equal(model({status:'not_applicable'}),'No model requests recorded');
});
test('published summaries never claim local raw-evidence verification',()=>{
  const published=evidence({evidence_source:'published_summary',complete_heldout:true,
    heldout_integrity:'verified',heldout_settings_verified:true});
  assert.equal(published.complete,false);
  assert.match(published.completion,/Published summary/);
  assert.match(published.integrity,/not been reverified/);
  assert.match(published.settings,/committed report/);
  const local=evidence({complete_heldout:true,heldout_integrity:'verified',heldout_settings_verified:true});
  assert.equal(local.complete,true);assert.match(local.integrity,/digest verified/);
});
test('separate goals stay grouped before workload and method',()=>{
  const report={rows:[{goal:'min-delay',length:16,method:'sweep'},
    {goal:'min-area',length:16,method:'four-agent'},
    {goal:'min-area',length:16,method:'sweep'}]};
  assert.deepEqual(rows(report).map(r=>[r.goal,r.method]),[
    ['Minimum cells','Sweep'],['Minimum cells','Four-agent'],['Minimum cycles × depth','Sweep']]);
});
test('constraint labels preserve both ceilings and never guess legacy limits',()=>{
  assert.equal(constraints(null),'Constraints unavailable');
  assert.equal(constraints({alpha:4,target_latency:4,target_area:null}),
    'cycles ≤ 4 · cells ≤ 4 × baseline');
  assert.equal(constraints({alpha:1.5,target_area:800}),
    'cells ≤ min(800, ceil(1.5 × baseline))');
  assert.equal(constraints({target_latency:2,target_area:1000}),
    'cycles ≤ 2 · cells ≤ 1,000');
});
