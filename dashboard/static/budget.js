/* Pure budget presentation; shared by the browser and offline Node tests. */
(function (root) {
  'use strict';
  function view(run) {
    const usage = run.usage || {};
    const settings = run.inference_settings || {};
    const tokens = usage.accounted_tokens ?? 0;
    const tokenLimit = usage.token_limit ?? settings.tokens ?? null;
    const dollars = usage.estimated_cost_usd ?? 0;
    const dollarLimit = usage.dollar_limit ?? settings.dollars ?? null;
    const stop = run.budget_stop || {};
    const detail = stop.limiting_budgets ? stop : usage.last_rejection || {};
    const tokensLeft = tokenLimit == null ? null : Math.max(0, tokenLimit - tokens);
    const dollarsLeft = dollarLimit == null ? null : Math.max(0, dollarLimit - dollars);
    const number = (n) => Number(n).toLocaleString('en-US');
    const money = (n) => '$' + Number(n).toFixed(4);
    let reason = '';
    if (run.status === 'budget_stopped' || run.status === 'setup_failed' && run.budget_stop) {
      if (detail.limiting_budgets?.length) {
        const parts = [];
        if (detail.limiting_budgets.includes('tokens')) {
          parts.push(`Next ${detail.role || 'model'} request reserves ${number(detail.next_request_tokens)} tokens; ${number(detail.tokens_remaining)} remain.`);
        }
        if (detail.limiting_budgets.includes('dollars')) {
          parts.push(`Next request reserves ${money(detail.next_request_estimated_dollars)}; ${money(detail.estimated_dollars_remaining)} remain.`);
        }
        reason = parts.join(' ') + ' The request was not sent.';
      } else if (stop.code === 'accounting_blocked') {
        reason = 'Usage accounting stopped this session. Unknown usage retains its reservation; inspect the request records before starting another session.';
      } else {
        reason = stop.message || run.termination_reason || 'A session limit stopped this run.';
        if (!run.budget_stop && reason.includes('reservation')) {
          reason += ' This older run did not record the limiting budget or next-request size.';
        }
      }
    }
    if (run.usage_journal_error) {
      reason = 'Latest usage journal could not be verified. Displayed checkpoint totals may be incomplete; inspect accounting before starting another run.';
    }
    return {
      visible: Boolean(run.inference_settings || tokens || dollars),
      tokens: `${number(tokens)} accounted / ${tokenLimit == null ? 'unknown' : number(tokenLimit)} tokens` +
              (tokensLeft == null ? '' : ` · ${number(tokensLeft)} remaining`),
      dollars: `${money(dollars)} estimated / ${dollarLimit == null ? 'unknown' : money(dollarLimit)}` +
               (dollarsLeft == null ? '' : ` · ${money(dollarsLeft)} remaining`),
      reserved: usage.retained_reservation_tokens || 0,
      reason
    };
  }
  if (typeof module !== 'undefined' && module.exports) module.exports = {view};
  else root.BudgetDisplay = {view};
})(typeof window !== 'undefined' ? window : globalThis);
