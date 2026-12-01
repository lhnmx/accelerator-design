// ChipStudio · Visual-First AI Hardware Lab

let selectedGoal = "min-latency";
let currentRunId = null;
let currentRunData = null;
let selectedStepKey = null;
let pollTimer = null;
let sessionRunning = false;
let activeServerStatus = {running:false,status:"idle"};
let inspectedStep = false;
let requestedRunId = null;

const el = (id) => document.getElementById(id);

function escapeHtml(s) {
  return String(s ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

// -------------------------------------------------------------
// Controls: Goal Pills, Tabs, Run, Refresh
// -------------------------------------------------------------
document.querySelectorAll(".goal-pill").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".goal-pill").forEach((b) => b.classList.remove("active"));
    btn.classList.add("active");
    selectedGoal = btn.dataset.goal || "min-latency";
    el("latency-input").value = selectedGoal === "min-area" ? 4 : "";
    if (btn.dataset.prompt) el("prompt-input").value = btn.dataset.prompt;
  });
});

document.querySelectorAll(".tab-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".tab-btn").forEach((b) => b.classList.remove("active"));
    btn.classList.add("active");
    const target = btn.dataset.tab;
    ["timeline", "table", "rtl"].forEach((t) => {
      el(`tab-${t}`).classList.toggle("hidden", t !== target);
    });
  });
});

el("build-btn").addEventListener("click", async () => {
  const btn = el("build-btn");
  btn.disabled = true;
  btn.classList.add("opacity-60");
  try {
    const res = await fetch("/api/start-run", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        mode: "real",
        goal: selectedGoal,
        method: el("engine-select").value,
        prompt: el("prompt-input").value.trim(),
        length: Number(el("length-input").value),
        candidates: Number(el("limit-input").value),
        min_candidates: Number(el("minimum-input").value),
        patience: Number(el("patience-input").value),
        target_latency: el("latency-input").value ? Number(el("latency-input").value) : null,
        target_area: el("area-input").value ? Number(el("area-input").value) : null,
        model: el("model-input").value,
        dollars: Number(el("budget-input").value),
        tokens: Number(el("tokens-input").value),
        input_rate: Number(el("input-rate").value),
        output_rate: Number(el("output-rate").value),
      }),
    });
    const data = await res.json();
    if (data.error) throw new Error(data.error);
    sessionRunning = true;
    currentRunId = data.record_id || data.run_id;
    requestedRunId = currentRunId;
    selectedStepKey = null;
    setStatus("Running...", "bg-blue-500 animate-pulse");
    updateLiveBanner({ running: true, status: "running", phase: "baseline", phase_detail: "Starting subprocess..." });
    startPolling();
  } catch (err) {
    setStatus(err.message || "Error", "bg-red-500");
    updateLiveBanner({ running: false, status: "failed", error: err.message });
  } finally {
    btn.disabled = sessionRunning;
    btn.classList.toggle("opacity-60", sessionRunning);
  }
});

function updateApiSettings() {
  el("api-settings").classList.toggle("hidden",
    el("engine-select").value === "sweep" && !el("extend-budget-input").checked);
}
el("engine-select").addEventListener("change", updateApiSettings);
el("extend-budget-input").addEventListener("change", () => {
  if (el("extend-budget-input").checked && currentRunData?.cli_arguments) {
    const saved = currentRunData.cli_arguments;
    el("tokens-input").value = Math.max(Number(el("tokens-input").value), saved.tokens || 0);
    el("budget-input").value = Math.max(Number(el("budget-input").value), saved.dollars_per_run || 0);
  }
  updateApiSettings();
});
for (const action of ["pause", "continue", "stop"]) {
  el(`${action}-btn`).addEventListener("click", async () => {
    const button = el(`${action}-btn`);
    button.disabled = true;
    try {
      const res = await fetch(`/api/${action}`, {method: "POST", headers: {"Content-Type": "application/json"},
        body: JSON.stringify({run_id: currentRunId, candidates: Number(el("limit-input").value),
          extend_budgets: el("extend-budget-input").checked,
          tokens: Number(el("tokens-input").value), dollars: Number(el("budget-input").value)})});
      const data = await res.json();
      if (!res.ok || data.error) throw new Error(data.error || "Control request failed");
      el("session-reason").textContent = action === "continue" ? "Continuing with cumulative session accounting." : `${action} requested; finishing the current operation.`;
      if (action === "continue") {
        currentRunId = data.record_id || data.run_id;
        requestedRunId = currentRunId;
        sessionRunning = true;
        el("build-btn").disabled = true;
      }
      startPolling();
    } catch (err) {
      el("session-reason").textContent = err.message;
      button.disabled = false;
    }
  });
}

el("refresh-btn").addEventListener("click", () => loadRuns(true));

el("run-select").addEventListener("change", (e) => {
  requestedRunId = null;
  currentRunId = e.target.value;
  selectedStepKey = null;
  inspectedStep = false;
  if (currentRunId) loadRunDetails(currentRunId);
});

el("copy-rtl-btn").addEventListener("click", () => {
  navigator.clipboard.writeText(el("rtl-code").textContent || "");
  el("copy-rtl-btn").textContent = "Copied!";
  setTimeout(() => (el("copy-rtl-btn").textContent = "Copy Verilog"), 1500);
});

function setStatus(text, dotClass) {
  el("status-text").textContent = text;
  el("status-dot").className = `h-2 w-2 rounded-full ${dotClass}`;
}

// -------------------------------------------------------------
// Data Loading & Polling
// -------------------------------------------------------------
async function loadRuns(autoSelectNewest = false) {
  try {
    const res = await fetch("/api/runs");
    const data = await res.json();
    const runs = data.runs || [];
    const sel = el("run-select");
    sel.innerHTML = "";
    if (!runs.length) {
      sel.innerHTML = '<option value="">No runs yet</option>';
      return;
    }
    runs.forEach((r) => {
      const opt = document.createElement("option");
      opt.value = r.record_id || r.run_id;
      const lat = r.best_latency != null ? `${r.best_latency}c` : "…";
      opt.textContent = `${r.method} · N=${r.length} · ${lat} · ${r.status} · ${r.record_id || r.run_id}`;
      sel.appendChild(opt);
    });
    if (autoSelectNewest || !currentRunId || !runs.some((r) => (r.record_id || r.run_id) === currentRunId)) {
      currentRunId = runs[0].record_id || runs[0].run_id;
    }
    sel.value = currentRunId;
    await loadRunDetails(currentRunId);
  } catch (e) {
    console.error(e);
  }
}

async function loadRunDetails(runId) {
  try {
    const res = await fetch(`/api/runs/${encodeURIComponent(runId)}`);
    const run = await res.json();
    if (!run || run.error) return;
    if (runId !== currentRunId) return; // Ignore a stale fetch after selection changes.
    currentRunData = run;
    el("extend-budget-input").disabled = !run.inference_settings;
    if (!run.inference_settings) el("extend-budget-input").checked = false;
    updateApiSettings();
    renderAll(run);
    updateLiveBanner(RunView.statusForSelection(activeServerStatus, run, requestedRunId));
    if (!pollTimer && RunView.shouldPoll(activeServerStatus, run)) startPolling();
  } catch (e) {
    console.error(e);
  }
}

function updateLiveBanner(st) {
  sessionRunning = Boolean(st && st.running);
  el("build-btn").disabled = sessionRunning;
  el("pause-btn").disabled = !sessionRunning || Boolean(st.pending_control);
  el("stop-btn").disabled = !sessionRunning || st.pending_control === "stop";
  el("continue-btn").disabled = sessionRunning || !currentRunData?.can_continue;
  const banner = el("live-banner");
  const errBox = el("live-error");
  if (!banner) return;

  if (!st || (st.status === "idle" && !st.running)) {
    banner.classList.add("hidden");
    return;
  }

  banner.classList.remove("hidden");
  el("live-run-id").textContent = st.run_id ? `Run: ${st.run_id}` : "";

  if (st.error || st.status === "failed") {
    el("live-dot").className = "h-2.5 w-2.5 rounded-full bg-red-500";
    el("live-title").textContent = "Run Failed";
    el("live-detail").textContent = "";
    errBox.classList.remove("hidden");
    errBox.textContent = st.error || "Unknown error";
  } else if (st.observing) {
    setStatus("Observing...", "bg-blue-500 animate-pulse");
    el("live-dot").className = "h-2.5 w-2.5 rounded-full bg-blue-500";
    el("live-title").textContent = "External run · read only";
    el("live-detail").textContent = `${st.phase_detail || "Waiting for checkpoints"} · Controls apply to dashboard-launched sessions.`;
    errBox.classList.add("hidden");
  } else if (!st.running) {
    el("live-dot").className = "h-2.5 w-2.5 rounded-full bg-emerald-500";
    el("live-title").textContent = st.status || "Finished";
    el("live-detail").textContent = st.termination_reason || "";
    errBox.classList.add("hidden");
  } else {
    el("live-dot").className = "h-2.5 w-2.5 rounded-full bg-blue-500 animate-ping";
    el("live-title").textContent = "Live Execution";
    el("live-detail").textContent = st.pending_control ? `${st.pending_control} requested; finishing the current operation.` : st.phase_detail || "Working...";
    errBox.classList.add("hidden");
  }

  const activePhase = st.phase || "baseline";
  document.querySelectorAll("#live-stages .stage-chip").forEach((chip) => {
    const isThis = chip.dataset.stage === activePhase && (st.running || st.observing);
    if (isThis) {
      chip.className = "stage-chip px-2.5 py-1.5 rounded-lg bg-blue-50 border border-blue-400 text-blue-700 text-center font-semibold animate-pulse";
    } else {
      chip.className = "stage-chip px-2.5 py-1.5 rounded-lg bg-slate-100 border border-slate-200 text-slate-500 text-center";
    }
  });
}

function startPolling() {
  if (pollTimer) clearInterval(pollTimer);
  pollTimer = setInterval(async () => {
    try {
      const sRes = await fetch("/api/status");
      const st = await sRes.json();
      activeServerStatus = st;
      updateLiveBanner(RunView.statusForSelection(st, currentRunData, requestedRunId));
      const activeId = st.record_id || st.run_id;
      if (st.running && activeId && activeId !== currentRunId) {
        currentRunId = activeId;
        selectedStepKey = null;
      }
      await loadRuns(false);
      if (!RunView.shouldPoll(st, currentRunData)) {
        clearInterval(pollTimer);
        pollTimer = null;
        setStatus(st.status === "failed" ? "Failed" : "Ready", st.status === "failed" ? "bg-red-500" : "bg-emerald-500");
        await loadRuns(false);
      }
    } catch (_) {}
  }, 800);
}

// -------------------------------------------------------------
// Render All Sections
// -------------------------------------------------------------
function renderAll(run) {
  const budgetDisplay = BudgetDisplay.view(run);
  el("budget-panel").classList.toggle("hidden", !budgetDisplay.visible);
  el("budget-tokens").textContent = budgetDisplay.tokens;
  el("budget-dollars").textContent = budgetDisplay.dollars;
  el("budget-reason").textContent = budgetDisplay.reason;
  el("budget-reservations").textContent = budgetDisplay.reserved
    ? `${budgetDisplay.reserved.toLocaleString()} tokens are retained reservations with unconfirmed usage.`
    : "Usage is reconciled from model responses; dollar amounts use the configured price estimates.";
  renderKpis(run);
  renderChipSection(run);
  renderTradeoffChart(run);
  renderTimeline(run);
  renderTable(run);
  renderRtl(run);
  const p = run.progress || {};
  const used = run.usage?.estimated_cost_usd || 0;
  const budget = run.inference_settings?.dollars;
  el("session-progress").textContent = `Iteration ${p.attempts ?? run.attempts?.length ?? 0} / ${p.limit ?? run.config?.candidate_limit ?? "—"} · ${p.distinct_evaluated ?? "—"} distinct tested` +
    (p.segment_distinct_evaluated != null ? ` · current exploration ${p.segment_distinct_evaluated}/${p.minimum} minimum` : "") +
    (budget != null ? ` · $${Math.max(0, budget-used).toFixed(4)} estimated budget remaining` : " · no API cost");
  el("session-reason").textContent = `${run.phase_detail || ""} · ${run.budget_stop?.message || run.termination_reason || "In progress"}` +
    (run.continuation_unavailable_reason ? ` · Continue unavailable: ${run.continuation_unavailable_reason}` : "") +
    (run.stop_recommendations?.length ? ` · ${run.stop_recommendations.length} early stop recommendation(s) overridden` : "");
  el("continue-btn").disabled = sessionRunning || !run.can_continue;
}

function renderKpis(run) {
  const baseline = run.baseline || {};
  const selected = run.selected || {};
  const usage = run.usage || {};
  const config = run.config || {};
  const cap = run.effective_resource_cap ?? run.resource_cap;

  const baseLat = baseline.latency;
  const bestLat = selected.latency;
  const speedDelta = el("kpi-speed-delta");
  if (bestLat != null && baseLat != null) {
    el("kpi-speed").textContent = `${(baseLat / bestLat).toFixed(1)}×`;
    el("kpi-speed-sub").textContent = `${bestLat} cycles (was ${baseLat})`;
    if (speedDelta) {
      const saved = baseLat - bestLat;
      speedDelta.textContent = saved > 0 ? `-${saved}c` : "0c";
      speedDelta.classList.remove("hidden");
    }
  } else {
    el("kpi-speed").textContent = "—";
    el("kpi-speed-sub").textContent = baseLat != null ? `Baseline ${baseLat}c` : "No baseline measurement";
    if (speedDelta) speedDelta.classList.add("hidden");
  }

  const depthDelta = el("kpi-depth-delta");
  if (selected.logic_depth != null) {
    el("kpi-depth").textContent = `${selected.logic_depth}`;
    el("kpi-depth-sub").textContent = selected.effective_delay != null ? `Cycles × depth: ${selected.effective_delay.toLocaleString()} (proxy)` : "Logic depth";
    if (depthDelta && baseline.logic_depth != null) {
      const pct = Math.round(((baseline.logic_depth - selected.logic_depth) / baseline.logic_depth) * 100);
      depthDelta.textContent = pct >= 0 ? `-${pct}%` : `+${Math.abs(pct)}%`;
      depthDelta.classList.remove("hidden");
    } else if (depthDelta) {
      depthDelta.classList.add("hidden");
    }
  } else {
    el("kpi-depth").textContent = "—";
    el("kpi-depth-sub").textContent = "Logic depth (ltp)";
    if (depthDelta) depthDelta.classList.add("hidden");
  }

  if (selected.resources != null) {
    const pct = cap > 0 ? Math.round((selected.resources / cap) * 100) : null;
    el("kpi-size").textContent = Number(selected.resources).toLocaleString();
    el("kpi-size-pct").textContent = pct == null ? "No resource cap recorded" : `${pct}% of ${Number(cap).toLocaleString()}`;
    el("kpi-size-bar").style.width = `${Math.min(100, pct || 0)}%`;
    el("kpi-size-bar").className = `h-full rounded-full transition-all ${pct > 100 ? "bg-amber-500" : "bg-blue-600"}`;
  } else {
    el("kpi-size").textContent = "—";
    el("kpi-size-pct").textContent = "";
    el("kpi-size-bar").style.width = "0%";
  }

  const passed = selected.status === "pass" && run.progress?.feasible !== false;
  el("kpi-status").textContent = passed ? "Pass" : selected.status === "pass" ? "Outside constraints" : (run.status || "Pending");
  el("kpi-status").className = `text-2xl font-bold mt-0.5 ${passed ? "text-emerald-600" : "text-amber-600"}`;

  if (config.method === "sweep" || config.method === "scripted") {
    el("kpi-cost").textContent = "$0.00 · Deterministic";
  } else {
    const cost = Number(usage.estimated_cost_usd || 0).toFixed(4);
    const toks = Number(usage.accounted_tokens || 0).toLocaleString();
    el("kpi-cost").textContent = `~$${cost} · ${toks} accounted tok`;
  }

  el("run-meta").textContent = `${config.method || "run"} · N=${config.length || 16} · ${config.goal || "min-latency"}`;
}

// -------------------------------------------------------------
// Chip Blueprint & Stepper
// -------------------------------------------------------------
function getSteps(run) {
  const base = run.baseline || {};
  const steps = [{
    key: "baseline",
    short: "Base",
    lanes: 1,
    topology: "ripple",
    pipelined: false,
    storage_mode: "mux",
    adder_type: "behavioral",
    latency: base.latency ?? null,
    logic_depth: base.logic_depth ?? null,
    resources: base.resources ?? null,
    selected: RunView.winnerKey(run) === "baseline",
    feasible: base.status === "pass" && base.resources <= (run.effective_resource_cap ?? run.resource_cap)
      && (run.config?.target_latency == null || base.latency <= run.config.target_latency),
    isBase: true,
  }];
  (run.attempts || []).forEach((att, i) => {
    if (!att.proposal) return;
    const p = att.proposal;
    const r = att.result || {};
    steps.push({
      key: String(i),
      short: `#${att.number}`,
      lanes: p.lanes || 1,
      topology: p.topology || "ripple",
      pipelined: Boolean(p.pipelined),
      storage_mode: p.storage_mode || "mux",
      adder_type: p.adder_type || "behavioral",
      latency: r.latency ?? null,
      logic_depth: r.logic_depth ?? null,
      resources: r.resources ?? null,
      selected: RunView.winnerKey(run) === String(i),
      status: r.status || att.status || "pending",
      feasible: att.feasible,
      isBase: false,
    });
  });
  return steps;
}

function renderChipSection(run) {
  const steps = getSteps(run);
  if (!inspectedStep || selectedStepKey === null || !steps.some((s) => s.key === selectedStepKey)) {
    const win = steps.find((s) => s.selected) || steps[0];
    selectedStepKey = win ? win.key : "baseline";
  }

  const pills = el("step-pills");
  pills.innerHTML = "";
  steps.forEach((s) => {
    const btn = document.createElement("button");
    btn.type = "button";
    const active = s.key === selectedStepKey;
    btn.className = `step-pill px-2.5 py-1 rounded-md border text-[11px] font-medium transition flex items-center gap-1 ${active ? "active" : "border-slate-200 text-slate-600 hover:bg-slate-50"}`;
    const dotColor = s.isBase ? "bg-slate-400" : s.selected ? "bg-emerald-500" : s.feasible === false ? "bg-amber-500" : "bg-blue-500";
    btn.innerHTML = `<span class="h-1.5 w-1.5 rounded-full ${dotColor}"></span><span>${s.short}</span>`;
    btn.onclick = () => {
      selectedStepKey = s.key;
      inspectedStep = true;
      renderChipSection(currentRunData);
    };
    pills.appendChild(btn);
  });

  const idx = steps.findIndex((s) => s.key === selectedStepKey);
  const curr = steps[idx] || steps[0];
  const prev = idx > 0 ? steps[idx - 1] : null;

  const badge = el("arch-badge");
  if (curr.isBase) {
    badge.textContent = "Baseline";
    badge.className = "text-[11px] font-mono px-2 py-0.5 rounded-full bg-slate-100 text-slate-600 border border-slate-200";
  } else if (curr.selected) {
    badge.textContent = `Attempt ${curr.short} · Winner`;
    badge.className = "text-[11px] font-mono px-2 py-0.5 rounded-full bg-emerald-50 text-emerald-700 border border-emerald-200";
  } else if (curr.feasible === false) {
    badge.textContent = `Attempt ${curr.short} · Outside constraints`;
    badge.className = "text-[11px] font-mono px-2 py-0.5 rounded-full bg-amber-50 text-amber-700 border border-amber-200";
  } else {
    badge.textContent = `Attempt ${curr.short} · ${curr.feasible ? "Feasible" : curr.status || "Pending"}`;
    badge.className = "text-[11px] font-mono px-2 py-0.5 rounded-full bg-blue-50 text-blue-700 border border-blue-200";
  }

  const changed = {
    storage: prev ? curr.storage_mode !== prev.storage_mode : false,
    lanes: prev ? curr.lanes !== prev.lanes : false,
    topo: prev ? curr.topology !== prev.topology : false,
    adder: prev ? curr.adder_type !== prev.adder_type : false,
    pipe: prev ? curr.pipelined !== prev.pipelined : false,
  };

  // 5 Knob Badges
  const knob = (name, val, isChanged) => `
    <div class="p-2 rounded-lg border ${isChanged ? "border-blue-400 bg-blue-50/50" : "border-slate-200 bg-slate-50/60"}">
      <div class="text-[10px] text-slate-400 uppercase font-medium">${name}</div>
      <div class="text-xs font-mono font-semibold text-slate-900 mt-0.5">${val}</div>
    </div>
  `;
  el("knob-strip").innerHTML = [
    knob("Lanes", `${curr.lanes}×`, changed.lanes),
    knob("Topology", curr.topology, changed.topo),
    knob("Pipeline", curr.pipelined ? "ON" : "OFF", changed.pipe),
    knob("Storage", curr.storage_mode, changed.storage),
    knob("Adder", curr.adder_type === "carry_save" ? "CSA" : "std", changed.adder),
  ].join("");

  el("chip-svg").innerHTML = buildChipSvg(curr, changed);
}

function buildChipSvg(c, ch) {
  const lanes = c.lanes || 1;
  const topo = c.topology || "ripple";
  const pipelined = Boolean(c.pipelined);
  const storageMode = c.storage_mode || "mux";
  const adderType = c.adder_type || "behavioral";

  // Light ceramic IC package & silicon die frame (viewBox 760 x 260)
  let svg = `
    <defs>
      <pattern id="die-grid" width="16" height="16" patternUnits="userSpaceOnUse">
        <path d="M 16 0 L 0 0 0 16" fill="none" stroke="#e2e8f0" stroke-width="0.7" />
      </pattern>
      <linearGradient id="gold-pin" x1="0" y1="0" x2="1" y2="0">
        <stop offset="0%" stop-color="#f59e0b"/>
        <stop offset="50%" stop-color="#fcd34d"/>
        <stop offset="100%" stop-color="#d97706"/>
      </linearGradient>
    </defs>
  `;

  // Top & Bottom Gold IC Pins
  for (let i = 0; i < 14; i++) {
    const px = 110 + i * 42;
    svg += `<rect x="${px}" y="8" width="14" height="14" rx="2" fill="url(#gold-pin)" stroke="#b45309" stroke-width="0.6" />`;
    svg += `<rect x="${px}" y="238" width="14" height="14" rx="2" fill="url(#gold-pin)" stroke="#b45309" stroke-width="0.6" />`;
  }

  // Left Input Pins + Labels
  const leftPins = [
    { y: 55, label: "clk" },
    { y: 85, label: "rst" },
    { y: 115, label: "start" },
    { y: 155, label: "a[8N]" },
    { y: 195, label: "b[8N]" },
  ];
  leftPins.forEach((p) => {
    svg += `<rect x="18" y="${p.y}" width="26" height="12" rx="2" fill="url(#gold-pin)" stroke="#b45309" stroke-width="0.6" />`;
    svg += `<text x="52" y="${p.y + 9}" font-size="8" font-family="JetBrains Mono, monospace" fill="#475569">${p.label}</text>`;
  });

  // Right Output Pins + Labels
  const rightPins = [
    { y: 75, label: "busy" },
    { y: 120, label: "done" },
    { y: 175, label: "result[31:0]" },
  ];
  rightPins.forEach((p) => {
    svg += `<rect x="716" y="${p.y}" width="26" height="12" rx="2" fill="url(#gold-pin)" stroke="#b45309" stroke-width="0.6" />`;
    svg += `<text x="708" y="${p.y + 9}" text-anchor="end" font-size="8" font-family="JetBrains Mono, monospace" fill="#475569">${p.label}</text>`;
  });

  // Light IC Package & Etched Silicon Die
  svg += `
    <rect x="44" y="22" width="672" height="216" rx="14" fill="#ffffff" stroke="#94a3b8" stroke-width="2" />
    <circle cx="60" cy="38" r="5" fill="#e2e8f0" stroke="#94a3b8" stroke-width="1" />
    <rect x="86" y="34" width="566" height="192" rx="8" fill="#f8fafc" stroke="#cbd5e1" stroke-width="1.5" />
    <rect x="86" y="34" width="566" height="192" rx="8" fill="url(#die-grid)" />
    <text x="96" y="48" font-size="8" font-family="JetBrains Mono, monospace" fill="#64748b">SILICON DIE · DOT_PRODUCT · ${lanes}L-${topo.toUpperCase()}</text>
  `;

  // Block 1: Input Buffer (x: 98..194)
  const bufStroke = ch.storage ? "#0284c7" : "#94a3b8";
  const bufBg = ch.storage ? "#e0f2fe" : "#ffffff";
  svg += `
    <rect x="98" y="60" width="96" height="150" rx="6" fill="${bufBg}" stroke="${bufStroke}" stroke-width="${ch.storage ? 2 : 1.2}" />
    <text x="146" y="76" text-anchor="middle" font-size="9.5" font-weight="600" font-family="Inter, sans-serif" fill="#0f172a">INPUT BUFFER</text>
    <text x="146" y="90" text-anchor="middle" font-size="8.5" font-family="JetBrains Mono, monospace" fill="#0284c7">${storageMode === "shift" ? "SHIFT REG" : "INDEX MUX"}</text>
  `;
  for (let i = 0; i < 4; i++) {
    const ry = 104 + i * 22;
    svg += `<rect x="110" y="${ry}" width="72" height="14" rx="2" fill="#f1f5f9" stroke="#cbd5e1" />`;
    if (storageMode === "shift" && i < 3) {
      svg += `<path d="M 146 ${ry + 14} L 146 ${ry + 22}" stroke="#0284c7" stroke-width="1.2" />`;
    }
  }
  svg += `<text x="146" y="200" text-anchor="middle" font-size="8" font-family="JetBrains Mono, monospace" fill="#64748b">${storageMode === "shift" ? `>> ${8 * lanes}b/cyc` : `idx += ${lanes}`}</text>`;

  // Interconnect: Buffer -> MAC Array
  svg += `<line x1="194" y1="135" x2="218" y2="135" stroke="#0284c7" stroke-width="2" class="signal-trace" />`;

  // Block 2: Parallel MAC Array (x: 218..364)
  const macStroke = ch.lanes ? "#2563eb" : "#94a3b8";
  const macBg = ch.lanes ? "#eff6ff" : "#ffffff";
  svg += `
    <rect x="218" y="56" width="146" height="158" rx="6" fill="${macBg}" stroke="${macStroke}" stroke-width="${ch.lanes ? 2 : 1.2}" />
    <text x="291" y="72" text-anchor="middle" font-size="9.5" font-weight="600" font-family="Inter, sans-serif" fill="#0f172a">MAC ARRAY (×${lanes})</text>
  `;
  const cellsToDraw = Math.min(lanes, 16);
  const cols = lanes === 1 ? 1 : lanes <= 4 ? 2 : 4;
  const rows = Math.ceil(cellsToDraw / cols);
  const cellW = Math.floor(120 / cols) - 4;
  const cellH = Math.min(24, Math.floor(110 / rows) - 4);
  for (let i = 0; i < cellsToDraw; i++) {
    const r = Math.floor(i / cols);
    const col = i % cols;
    const cx = 232 + col * (cellW + 4);
    const cy = 84 + r * (cellH + 4);
    svg += `
      <rect x="${cx}" y="${cy}" width="${cellW}" height="${cellH}" rx="3" fill="#dbeafe" stroke="#3b82f6" stroke-width="1" />
      <text x="${cx + cellW / 2}" y="${cy + cellH / 2 + 3}" text-anchor="middle" font-size="8" font-family="JetBrains Mono, monospace" fill="#1d4ed8">×</text>
    `;
  }
  if (lanes > 16) {
    svg += `<text x="291" y="206" text-anchor="middle" font-size="8" font-family="JetBrains Mono, monospace" fill="#2563eb">+${lanes - 16} more lanes</text>`;
  } else {
    svg += `<text x="291" y="206" text-anchor="middle" font-size="8" font-family="JetBrains Mono, monospace" fill="#64748b">8b × 8b signed</text>`;
  }

  // Interconnect: MAC -> Adder
  svg += `<line x1="364" y1="135" x2="388" y2="135" stroke="#059669" stroke-width="2" class="signal-trace" />`;

  // Block 3: Adder Network (x: 388..524)
  const addStroke = ch.topo || ch.adder ? "#059669" : "#94a3b8";
  const addBg = ch.topo || ch.adder ? "#ecfdf5" : "#ffffff";
  const addLabel = lanes === 1 ? "PASS-THRU" : adderType === "carry_save" ? "CARRY-SAVE" : topo === "tree" ? "ADDER TREE" : "RIPPLE CHAIN";
  svg += `
    <rect x="388" y="56" width="136" height="158" rx="6" fill="${addBg}" stroke="${addStroke}" stroke-width="${ch.topo || ch.adder ? 2 : 1.2}" />
    <text x="456" y="72" text-anchor="middle" font-size="9.5" font-weight="600" font-family="Inter, sans-serif" fill="#0f172a">${addLabel}</text>
  `;
  if (lanes === 1) {
    svg += `<line x1="400" y1="135" x2="512" y2="135" stroke="#059669" stroke-width="2" />`;
  } else if (adderType === "carry_save") {
    svg += `
      <rect x="404" y="92" width="104" height="28" rx="4" fill="#d1fae5" stroke="#10b981" />
      <text x="456" y="110" text-anchor="middle" font-size="8.5" font-family="JetBrains Mono, monospace" fill="#065f46">3:2 CSA TREE</text>
      <line x1="456" y1="120" x2="456" y2="142" stroke="#10b981" stroke-width="1.5" />
      <rect x="414" y="142" width="84" height="26" rx="4" fill="#d1fae5" stroke="#10b981" />
      <text x="456" y="159" text-anchor="middle" font-size="8.5" font-family="JetBrains Mono, monospace" fill="#065f46">FINAL CPA +</text>
    `;
  } else if (topo === "tree") {
    const lvl1 = [96, 122, 148, 174];
    const lvl2 = [109, 161];
    lvl1.forEach((y, i) => {
      svg += `<line x1="418" y1="${y}" x2="456" y2="${lvl2[Math.floor(i / 2)]}" stroke="#10b981" stroke-width="1.2" />`;
      svg += `<circle cx="418" cy="${y}" r="7" fill="#d1fae5" stroke="#10b981" />`;
    });
    lvl2.forEach((y) => {
      svg += `<line x1="456" y1="${y}" x2="494" y2="135" stroke="#10b981" stroke-width="1.4" />`;
      svg += `<circle cx="456" cy="${y}" r="8" fill="#d1fae5" stroke="#10b981" />`;
    });
    svg += `<circle cx="494" cy="135" r="9" fill="#d1fae5" stroke="#10b981" /><text x="494" y="138" text-anchor="middle" font-size="9" fill="#065f46">+</text>`;
  } else {
    for (let i = 0; i < 4; i++) {
      const cx = 408 + i * 32;
      if (i > 0) svg += `<line x1="${cx - 22}" y1="135" x2="${cx - 10}" y2="135" stroke="#10b981" stroke-width="1.5" />`;
      svg += `<circle cx="${cx}" cy="135" r="9" fill="#d1fae5" stroke="#10b981" /><text x="${cx}" y="138" text-anchor="middle" font-size="9" fill="#065f46">+</text>`;
    }
  }
  svg += `<text x="456" y="206" text-anchor="middle" font-size="8" font-family="JetBrains Mono, monospace" fill="#64748b">${c.logic_depth ? `depth = ${c.logic_depth}` : "32-bit partial"}</text>`;

  // Interconnect: Adder -> Pipeline
  svg += `<line x1="524" y1="135" x2="542" y2="135" stroke="${pipelined ? "#7c3aed" : "#94a3b8"}" stroke-width="2" class="signal-trace" />`;

  // Block 4: Pipeline Register (x: 542..574)
  if (pipelined) {
    svg += `
      <rect x="542" y="70" width="32" height="130" rx="4" fill="#f3e8ff" stroke="#7c3aed" stroke-width="${ch.pipe ? 2 : 1.5}" />
      <polygon points="552,192 564,192 558,182" fill="none" stroke="#6d28d9" stroke-width="1.2" />
      <text x="558" y="138" text-anchor="middle" font-size="8" font-family="JetBrains Mono, monospace" fill="#5b21b6" transform="rotate(-90 558 138)">DFF PIPE</text>
    `;
  } else {
    svg += `
      <rect x="542" y="116" width="32" height="38" rx="4" fill="#f1f5f9" stroke="#cbd5e1" stroke-dasharray="3 2" />
      <line x1="542" y1="135" x2="574" y2="135" stroke="#94a3b8" stroke-width="1.5" stroke-dasharray="3 2" />
    `;
  }

  // Interconnect: Pipeline -> Accumulator
  svg += `<line x1="574" y1="135" x2="590" y2="135" stroke="#d97706" stroke-width="2" class="signal-trace" />`;

  // Block 5: 32-bit Accumulator (x: 590..644)
  svg += `
    <rect x="590" y="75" width="54" height="120" rx="6" fill="#fef3c7" stroke="#d97706" stroke-width="1.3" />
    <text x="617" y="128" text-anchor="middle" font-size="9" font-weight="600" font-family="Inter, sans-serif" fill="#78350f">ACC</text>
    <text x="617" y="144" text-anchor="middle" font-size="8" font-family="JetBrains Mono, monospace" fill="#92400e">32-bit</text>
  `;

  return svg;
}

// -------------------------------------------------------------
// Visual Trade-off Chart (Cycles vs. Gates + Pareto + Tooltip)
// -------------------------------------------------------------
function renderTradeoffChart(run) {
  const svg = el("tradeoff-svg");
  const tooltip = el("chart-tooltip");
  const cap = run.effective_resource_cap ?? run.resource_cap;
  const pts = [];

  if (run.baseline && run.baseline.latency && run.baseline.resources) {
    pts.push({ key: "baseline", label: "Base", info: "1L ripple · mux", x: run.baseline.resources, y: run.baseline.latency, kind: "base" });
  }
  (run.attempts || []).forEach((a, idx) => {
    const r = a.result || {};
    const p = a.proposal || {};
    if (r.latency != null && r.resources != null) {
      pts.push({
        key: String(idx),
        label: `#${a.number}`,
        info: `${p.lanes || 1}L ${p.topology || "ripple"} ${p.storage_mode || "mux"}`,
        x: r.resources,
        y: r.latency,
        kind: RunView.winnerKey(run) === String(idx) ? "win" : a.feasible ? "ok" : "over",
      });
    }
  });

  if (!pts.length) {
    svg.innerHTML = `<text x="210" y="75" text-anchor="middle" font-size="11" fill="#94a3b8">Waiting for measurements...</text>`;
    return;
  }

  const maxX = Math.max((cap || 0) * 1.1, ...pts.map((p) => p.x)) * 1.05;
  const maxY = Math.max(...pts.map((p) => p.y)) * 1.15;
  const padL = 36, padR = 14, padT = 14, padB = 24;
  const W = 420 - padL - padR;
  const H = 150 - padT - padB;
  const sx = (v) => padL + (v / maxX) * W;
  const sy = (v) => padT + H - (v / maxY) * H;

  const capX = sx(cap);
  let out = "";
  // Soft gridlines
  for (let g = 1; g <= 3; g++) {
    const gy = padT + (H * g) / 4;
    out += `<line x1="${padL}" y1="${gy}" x2="${420 - padR}" y2="${gy}" stroke="#f1f5f9" stroke-width="1" />`;
  }

  out += `
    <line x1="${padL}" y1="${padT + H}" x2="${420 - padR}" y2="${padT + H}" stroke="#cbd5e1" stroke-width="1" />
    <line x1="${padL}" y1="${padT}" x2="${padL}" y2="${padT + H}" stroke="#cbd5e1" stroke-width="1" />
    <line x1="${capX}" y1="${padT}" x2="${capX}" y2="${padT + H}" stroke="#ef4444" stroke-width="1.2" stroke-dasharray="4 3" />
    <text x="${capX - 4}" y="${padT + 10}" text-anchor="end" font-size="9" font-family="JetBrains Mono, monospace" fill="#ef4444">Cap ${cap == null ? "pending" : cap.toLocaleString()}</text>
    <text x="${padL + W / 2}" y="145" text-anchor="middle" font-size="9" fill="#64748b">Chip Size (Gates) →</text>
    <text x="10" y="${padT + H / 2}" text-anchor="middle" font-size="9" fill="#64748b" transform="rotate(-90 10 ${padT + H / 2})">Cycles</text>
  `;

  // Pareto frontier among feasible points
  const feasiblePts = pts.filter((p) => p.kind !== "over").sort((a, b) => a.x - b.x);
  const pareto = [];
  let minY = Infinity;
  feasiblePts.forEach((p) => {
    if (p.y < minY) {
      pareto.push(p);
      minY = p.y;
    }
  });
  if (pareto.length > 1) {
    const d = pareto.map((p, i) => `${i === 0 ? "M" : "L"} ${sx(p.x)} ${sy(p.y)}`).join(" ");
    out += `<path d="${d}" fill="none" stroke="#10b981" stroke-width="1.5" stroke-dasharray="3 3" stroke-opacity="0.65" />`;
  }

  pts.forEach((p, idx) => {
    const cx = sx(p.x), cy = sy(p.y);
    const color = p.kind === "win" ? "#10b981" : p.kind === "over" ? "#f59e0b" : p.kind === "base" ? "#94a3b8" : "#3b82f6";
    if (p.kind === "win") {
      out += `<circle cx="${cx}" cy="${cy}" r="8" fill="#10b981" fill-opacity="0.2" />`;
    }
    out += `<circle class="tradeoff-point" data-pt-idx="${idx}" cx="${cx}" cy="${cy}" r="${p.kind === "win" ? 5 : 4.5}" fill="${color}" stroke="#ffffff" stroke-width="1.5" />`;
    out += `<text x="${cx}" y="${cy - 8}" text-anchor="middle" font-size="9" font-family="JetBrains Mono, monospace" fill="#334155" pointer-events="none">${p.label}</text>`;
  });

  svg.innerHTML = out;

  svg.querySelectorAll(".tradeoff-point").forEach((circle) => {
    const pt = pts[Number(circle.dataset.ptIdx)];
    circle.addEventListener("mouseenter", (e) => {
      if (!tooltip) return;
      tooltip.textContent = `${pt.label} · ${pt.info} · ${pt.y}c · ${Number(pt.x).toLocaleString()}g`;
      tooltip.classList.remove("hidden");
      const rect = svg.parentElement.getBoundingClientRect();
      const cRect = circle.getBoundingClientRect();
      tooltip.style.left = `${Math.max(8, Math.min(rect.width - 210, cRect.left - rect.left - 60))}px`;
      tooltip.style.top = `${Math.max(8, cRect.top - rect.top - 34)}px`;
    });
    circle.addEventListener("mouseleave", () => {
      if (tooltip) tooltip.classList.add("hidden");
    });
    circle.addEventListener("click", () => {
      selectedStepKey = pt.key;
      inspectedStep = true;
      renderChipSection(currentRunData);
    });
  });
}

// -------------------------------------------------------------
// Bottom Tabs: Timeline, Table, RTL
// -------------------------------------------------------------
function renderTimeline(run) {
  const box = el("tab-timeline");
  const attempts = run.attempts || [];
  if (!attempts.length) {
    box.innerHTML = `<div class="text-xs text-slate-400 text-center py-6">No agent attempts recorded yet.</div>`;
    return;
  }

  box.innerHTML = attempts.map((att, index) => {
    const p = att.proposal || {};
    const r = att.result || {};
    const badge = RunView.winnerKey(run) === String(index)
      ? `<span class="px-2 py-0.5 rounded-full text-[10px] font-semibold bg-emerald-50 text-emerald-700 border border-emerald-200">Winner</span>`
      : att.feasible
      ? `<span class="px-2 py-0.5 rounded-full text-[10px] font-medium bg-blue-50 text-blue-700 border border-blue-200">Feasible</span>`
      : `<span class="px-2 py-0.5 rounded-full text-[10px] font-medium bg-amber-50 text-amber-700 border border-amber-200">${escapeHtml(RunView.attemptStatus(run, att))}</span>`;

    const summary = p.hypothesis ? escapeHtml(p.hypothesis) : att.proposal ? `Proposed ${p.lanes} lanes (${p.topology || "ripple"})` : "No valid architecture proposal was recorded.";
    const architecture = att.proposal ? `${p.lanes}L · ${p.topology || "ripple"} · ${p.storage_mode || "mux"} · ${p.adder_type || "behavioral"}${p.pipelined ? " · pipe" : ""}` : "No proposal";
    const interp = r.status === "pass" ? `${r.latency} cycles · ${r.resources} generic cells` +
      (r.logic_depth != null ? ` · ${r.logic_depth} logic levels · cycles × depth = ${r.effective_delay} (proxy, not time)` : "") : escapeHtml(att.error || r.error || "");

    return `
      <div class="p-3 rounded-lg border border-slate-200 bg-slate-50/50 flex flex-col sm:flex-row sm:items-center justify-between gap-2">
        <div class="space-y-0.5">
          <div class="flex items-center gap-2">
            <span class="font-mono text-xs font-semibold text-slate-900">#${att.number}</span>
            <span class="text-xs font-medium text-slate-800">${escapeHtml(architecture)}</span>
            ${badge}
          </div>
          <p class="text-[11px] text-slate-600">${summary}</p>
          ${interp ? `<p class="text-[11px] text-slate-400">${interp}</p>` : ""}
        </div>
        <div class="flex items-center gap-4 text-xs font-mono shrink-0 text-slate-700">
          <span>${r.latency != null ? `${r.latency}c` : "—"}</span>
          <span>${r.logic_depth != null ? `d=${r.logic_depth}` : ""}</span>
          <span>${r.resources != null ? `${Number(r.resources).toLocaleString()}g` : "—"}</span>
        </div>
      </div>
    `;
  }).join("");
}

function renderTable(run) {
  const tbody = el("attempts-tbody");
  const base = run.baseline || {};
  const rows = [];
  rows.push(`
    <tr class="text-slate-400">
      <td class="py-2">Base</td><td>1</td><td>ripple</td><td>false</td><td>mux</td><td>behavioral</td>
      <td>${base.latency ?? "—"}</td><td>${base.logic_depth ?? "—"}</td>
      <td>${base.resources != null ? Number(base.resources).toLocaleString() : "—"}</td>
      <td class="py-2 text-right">Reference</td>
    </tr>
  `);
  (run.attempts || []).forEach((att, index) => {
    const p = att.proposal || {};
    const r = att.result || {};
    const winner = RunView.winnerKey(run) === String(index);
    const status = winner
      ? `<span class="text-emerald-600 font-semibold">Winner</span>`
      : att.feasible
      ? `<span class="text-blue-600">Feasible</span>`
      : `<span class="text-amber-600">${escapeHtml(RunView.attemptStatus(run, att))}</span>`;
    rows.push(`
      <tr class="${winner ? "bg-emerald-50/50" : "hover:bg-slate-50/80"} transition">
        <td class="py-2 pl-2 font-semibold">#${att.number}</td>
        <td>${p.lanes ?? "—"}</td>
        <td>${att.proposal ? p.topology || "ripple" : "—"}</td>
        <td>${att.proposal ? p.pipelined ? "true" : "false" : "—"}</td>
        <td>${att.proposal ? p.storage_mode || "mux" : "—"}</td>
        <td>${att.proposal ? p.adder_type || "behavioral" : "—"}</td>
        <td>${r.latency ?? "—"}</td>
        <td>${r.logic_depth ?? "—"}</td>
        <td>${r.resources != null ? Number(r.resources).toLocaleString() : "—"}</td>
        <td class="py-2 text-right">${status}</td>
      </tr>
    `);
  });
  tbody.innerHTML = rows.join("");
}

function renderRtl(run) {
  el("rtl-code").textContent = run.selected_rtl || "// No verified saved RTL available for this run.";
  el("copy-rtl-btn").disabled = !run.selected_rtl;
}

// Initial boot
loadRuns(true);
fetch("/api/status").then((r) => r.json()).then((st) => {
  activeServerStatus = st;
  updateLiveBanner(RunView.statusForSelection(st, currentRunData, requestedRunId));
  if (RunView.shouldPoll(st, currentRunData)) {
    setStatus(st.running ? "Running..." : "Observing...", "bg-blue-500 animate-pulse");
    startPolling();
  }
}).catch(() => {});
