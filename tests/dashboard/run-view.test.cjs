const assert=require('node:assert/strict');
const {test}=require('node:test');
const {winnerKey,statusForSelection,attemptStatus,shouldPoll}=require('../../dashboard/static/run-view.js');
test('missing selection is never presented as a winner',()=>{
 assert.equal(winnerKey({status:'setup_failed',baseline:{status:'simulate_failed'}}),null);
});
test('unfinished historical attempts do not look active or measured',()=>{
 assert.equal(attemptStatus({status:'budget_stopped'},{}),'Interrupted before evaluation');
 assert.equal(attemptStatus({status:'running'},{}),'Pending');
 assert.equal(attemptStatus({status:'completed'},{status:'invalid_proposal_or_role_output'}),'invalid_proposal_or_role_output');
});
test('a skipped repeat is not presented as an interrupted evaluation',()=>{
 assert.equal(attemptStatus({status:'completed'},{status:'duplicate_proposal',duplicate_of:1}),
  'Repeated design · skipped');
});
test('final winner is not the first historical improvement',()=>{
 const run={baseline:{candidate_hash:'base'},selected:{candidate_hash:'winner'},attempts:[
  {candidate_hash:'old',selected:true,result:{status:'pass'}},
  {candidate_hash:'winner',selected:true,result:{status:'pass'}},
  {status:'invalid_proposal_or_role_output'}]};
 assert.equal(winnerKey(run),'1');
});
test('baseline stays selected when no candidate improves it',()=>{
 assert.equal(winnerKey({baseline:{candidate_hash:'base'},selected:{candidate_hash:'base'},attempts:[
  {candidate_hash:'over-cap',result:{status:'pass'},selected:false}]}),'baseline');
});
test('exact measured snapshot wins among duplicates',()=>{
 assert.equal(winnerKey({selected:{candidate_hash:'same',artifacts:'first'},attempts:[
  {candidate_hash:'same',result:{status:'pass',artifacts:'first'}},
  {candidate_hash:'same',result:{status:'pass',artifacts:'second'}}]}),'0');
});
test('idle banner follows selected run, not a stale server result',()=>{
 const active={running:false,status:'budget_stopped',run_id:'old'};
 const current={status:'completed',run_id:'new',termination_reason:'candidate_limit'};
 assert.equal(statusForSelection(active,current).run_id,'new');
 assert.equal(statusForSelection(active,current).status,'completed');
 assert.equal(statusForSelection({...active,running:true},current).run_id,'old');
});
test('a requested launch failure remains visible without a new run artifact',()=>{
 const failure={running:false,status:'failed',run_id:'failed-new',record_id:'team/failed-new',error:'Budget exhausted'};
 const older={status:'completed',run_id:'old'};
 assert.equal(statusForSelection(failure,older,'team/failed-new').error,'Budget exhausted');
 assert.equal(statusForSelection(failure,older).run_id,'old');
});
test('an interrupted worker is shown as failed rather than still running',()=>{
 const run={run_id:'dead',status:'interrupted',termination_reason:'Worker exited before finalizing'};
 const result=statusForSelection({running:false,status:'interrupted'},run);
 assert.equal(result.running,false);
 assert.equal(result.status,'interrupted');
 assert.match(result.error,/Worker exited/);
});
test('external checkpoints refresh without claiming dashboard control',()=>{
 const idle={running:false,status:'idle'};
 const external={run_id:'cli-run',status:'running',phase:'tester',phase_detail:'Testing candidate'};
 const banner=statusForSelection(idle,external);
 assert.equal(banner.running,false);
 assert.equal(banner.observing,true);
 assert.equal(banner.phase,'tester');
 assert.equal(shouldPoll(idle,external),true);
 assert.equal(shouldPoll(idle,{...external,status:'completed'}),false);
 assert.equal(shouldPoll(idle,{...external,status:'interrupted'}),false);
});
test('owned workers retain priority while viewing historical evidence',()=>{
 const owned={running:true,status:'running',run_id:'owned',pending_control:'stop'};
 const historical={run_id:'old',status:'completed'};
 assert.equal(statusForSelection(owned,historical),owned);
 assert.equal(shouldPoll(owned,historical),true);
 assert.equal(shouldPoll({running:false},null),false);
});
