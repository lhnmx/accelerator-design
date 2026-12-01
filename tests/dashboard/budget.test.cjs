const assert = require('node:assert/strict');
const {test} = require('node:test');
const {view} = require('../../dashboard/static/budget.js');
test('token reservation stop never implies dollar exhaustion', () => {
  const result = view({status:'budget_stopped',inference_settings:{tokens:50000,dollars:10},
    usage:{accounted_tokens:19810,estimated_cost_usd:0.057715},
    budget_stop:{limiting_budgets:['tokens'],role:'designer',next_request_tokens:34103,tokens_remaining:30190}});
  assert.match(result.tokens,/30,190 remaining/);
  assert.match(result.dollars,/9\.9423 remaining/);
  assert.match(result.reason,/34,103 tokens/);
  assert.match(result.reason,/not sent/);
});
test('old artifacts never invent missing reservation details', () => {
  const result = view({status:'budget_stopped',termination_reason:'Insufficient budget for the next request reservation',
    inference_settings:{tokens:50000,dollars:10},usage:{accounted_tokens:19810}});
  assert.match(result.reason,/older run did not record/);
});
test('retained reservations and sweep costs stay distinct', () => {
  assert.equal(view({usage:{accounted_tokens:0,estimated_cost_usd:0}}).visible,false);
  const result=view({usage:{accounted_tokens:100,retained_reservation_tokens:100},
    status:'budget_stopped',budget_stop:{code:'accounting_blocked'}});
  assert.equal(result.reserved,100);
  assert.match(result.reason,/Unknown usage/);
});
test('unreadable journal makes checkpoint accounting explicitly incomplete', () => {
  const result=view({status:'interrupted',inference_settings:{tokens:10000,dollars:1},
    usage:{accounted_tokens:0},usage_journal_error:'digest mismatch'});
  assert.equal(result.visible,true);
  assert.match(result.reason,/checkpoint totals may be incomplete/);
});
