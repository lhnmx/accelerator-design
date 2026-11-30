// ChipStudio · Visual-First AI Hardware Lab

let selectedGoal = "min-latency";
let currentRunId = null;
let currentRunData = null;
let selectedStepKey = null;
let pollTimer = null;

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
    document.querySelectorAll(".goal-pill").forEach((b) => {
      b.classList.remove("active");
      b.classList.add("text-slate-600");
    });
    btn.classList.add("active");
    btn.classList.remove("text-slate-600");
    selectedGoal = btn.dataset.goal || "min-latency";
    if (btn.dataset.prompt) el("prompt-input").value = btn.dataset.prompt;
  });
});

document.querySelectorAll(".tab-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".tab-btn").forEach((b) => {
      b.classList.remove("active");
      b.classList.add("text-slate-400");
    });
    btn.classList.add("active");
    btn.classList.remove("text-slate-400");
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
        length: 16,
        candidates: 4,
      }),
    });
    const data = await res.json();
    if (data.error) throw new Error(data.error);
    setStatus("Running...", "bg-blue-500 animate-pulse");
    startPolling();
  } catch (err) {
    setStatus(err.message || "Error", "bg-red-500");
  } finally {
    btn.disabled = false;
    btn.classList.remove("opacity-60");
  }
});

el("refresh-btn").addEventListener("click", () => loadRuns(true));

el("run-select").addEventListener("change", (e) => {
  currentRunId = e.target.value;
  selectedStepKey = null;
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
      opt.value = r.run_id;
      const lat = r.best_latency != null ? `${r.best_latency}c` : "…";
      opt.textContent = `${r.method} · N=${r.length} · ${lat}`;
      sel.appendChild(opt);
    });
    if (autoSelectNewest || !currentRunId || !runs.some((r) => r.run_id === currentRunId)) {
      currentRunId = runs[0].run_id;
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
    currentRunData = run;
    renderAll(run);
  } catch (e) {
    console.error(e);
  }
}

function startPolling() {
  if (pollTimer) clearInterval(pollTimer);
  pollTimer = setInterval(async () => {
    try {
      const sRes = await fetch("/api/status");
      const st = await sRes.json();
      await loadRuns(false);
      if (!st.running) {
        clearInterval(pollTimer);
        pollTimer = null;
        setStatus(st.status === "failed" ? "Failed" : "Ready", st.status === "failed" ? "bg-red-500" : "bg-emerald-500");
        await loadRuns(true);
      }
    } catch (_) {}
  }, 1500);
}

// -------------------------------------------------------------
// Render All Sections
// -------------------------------------------------------------
function renderAll(run) {
  renderKpis(run);
  renderChipSection(run);
  renderTradeoffChart(run);
  renderTimeline(run);
  renderTable(run);
  renderRtl(run);
}

function renderKpis(run) {
  const baseline = run.baseline || {};
  const selected = run.selected || {};
  const usage = run.usage || {};
  const config = run.config || {};
  const cap = run.resource_cap || 8880;

  const baseLat = baseline.latency || 16;
  const bestLat = selected.latency;
  if (bestLat != null) {
    el("kpi-speed").textContent = `${(baseLat / bestLat).toFixed(1)}×`;
    el("kpi-speed-sub").textContent = `${bestLat} cycles (was ${baseLat})`;
  } else {
    el("kpi-speed").textContent = "—";
    el("kpi-speed-sub").textContent = `Baseline ${baseLat}c`;
  }

  if (selected.logic_depth != null) {
    el("kpi-depth").textContent = `${selected.logic_depth}`;
    el("kpi-depth-sub").textContent = selected.effective_delay != null ? `Delay: ${selected.effective_delay.toLocaleString()}` : "Logic depth";
  } else {
    el("kpi-depth").textContent = "—";
    el("kpi-depth-sub").textContent = "Logic depth (ltp)";
  }

  if (selected.resources != null) {
    const pct = Math.min(100, Math.round((selected.resources / cap) * 100));
    el("kpi-size").textContent = Number(selected.resources).toLocaleString();
    el("kpi-size-pct").textContent = `${pct}% of ${Number(cap).toLocaleString()}`;
    el("kpi-size-bar").style.width = `${pct}%`;
    el("kpi-size-bar").className = `h-full rounded-full transition-all ${pct > 100 ? "bg-amber-500" : "bg-blue-600"}`;
  } else {
    el("kpi-size").textContent = "—";
    el("kpi-size-pct").textContent = "";
    el("kpi-size-bar").style.width = "0%";
  }

  const passed = selected.status === "pass";
  el("kpi-status").textContent = passed ? "✓ Pass" : (run.status || "Pending");
  el("kpi-status").className = `text-2xl font-bold mt-0.5 ${passed ? "text-emerald-600" : "text-amber-600"}`;

  if (config.method === "sweep" || config.method === "scripted") {
    el("kpi-cost").textContent = "$0.00 · Deterministic";
  } else {
    const cost = Number(usage.estimated_cost_usd || 0).toFixed(4);
    const toks = Number(usage.accounted_tokens || 0).toLocaleString();
    el("kpi-cost").textContent = `$${cost} · ${toks} tok`;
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
    latency: base.latency ?? 16,
    logic_depth: base.logic_depth ?? null,
    resources: base.resources ?? null,
    selected: false,
    feasible: true,
    isBase: true,
  }];
  (run.attempts || []).forEach((att, i) => {
    const p = att.proposal || {};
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
      selected: Boolean(att.selected),
      feasible: att.feasible,
      isBase: false,
    });
  });
  return steps;
}

function renderChipSection(run) {
  const steps = getSteps(run);
  if (selectedStepKey === null || !steps.some((s) => s.key === selectedStepKey)) {
    const win = steps.find((s) => s.selected) || steps[steps.length - 1];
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
    badge.textContent = `Attempt ${curr.short} · Over Cap`;
    badge.className = "text-[11px] font-mono px-2 py-0.5 rounded-full bg-amber-50 text-amber-700 border border-amber-200";
  } else {
    badge.textContent = `Attempt ${curr.short} · Feasible`;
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
  const box = (x, y, w, h, title, sub, active, highlight) => `
    <rect x="${x}" y="${y}" width="${w}" height="${h}" rx="10"
      fill="${highlight ? "#eff6ff" : active ? "#ffffff" : "#f8fafc"}"
      stroke="${highlight ? "#2563eb" : active ? "#94a3b8" : "#cbd5e1"}"
      stroke-width="${highlight ? 2 : 1.5}" />
    <text x="${x + w / 2}" y="${y + h / 2 - 4}" text-anchor="middle" font-size="12" font-weight="600" font-family="Inter, sans-serif" fill="#0f172a">${title}</text>
    <text x="${x + w / 2}" y="${y + h / 2 + 14}" text-anchor="middle" font-size="10" font-family="JetBrains Mono, monospace" fill="#64748b">${sub}</text>
  `;
  const arrow = (x1, x2) => `
    <line x1="${x1}" y1="100" x2="${x2 - 5}" y2="100" stroke="#94a3b8" stroke-width="2" />
    <polygon points="${x2},100 ${x2 - 7},96 ${x2 - 7},104" fill="#94a3b8" />
  `;

  const storageSub = c.storage_mode === "shift" ? `shift >> ${8 * c.lanes}` : `mux [index+${c.lanes}]`;
  const laneSub = `${c.lanes} × (8b × 8b)`;
  const adderTitle = c.adder_type === "carry_save" ? "Carry-Save" : (c.topology === "tree" ? "Adder Tree" : "Ripple Add");
  const adderSub = c.lanes === 1 ? "pass-through" : (c.adder_type === "carry_save" ? "3:2 CSA + CPA" : c.topology);
  const pipeSub = c.pipelined ? "partial_q reg" : "bypassed";

  return [
    box(16, 45, 125, 110, "Input Buffer", storageSub, true, ch.storage),
    arrow(141, 173),
    box(173, 35, 140, 130, "Parallel MACs", laneSub, true, ch.lanes),
    arrow(313, 345),
    box(345, 35, 140, 130, adderTitle, adderSub, true, ch.topo || ch.adder),
    arrow(485, 517),
    box(517, 55, 105, 90, "Pipeline", pipeSub, c.pipelined, ch.pipe),
    arrow(622, 654),
    box(654, 45, 90, 110, "Result", "32-bit sum", true, false),
  ].join("");
}

// -------------------------------------------------------------
// Visual Trade-off Chart (Cycles vs. Gates)
// -------------------------------------------------------------
function renderTradeoffChart(run) {
  const svg = el("tradeoff-svg");
  const cap = run.resource_cap || 8880;
  const pts = [];

  if (run.baseline && run.baseline.latency && run.baseline.resources) {
    pts.push({ label: "Base", x: run.baseline.resources, y: run.baseline.latency, kind: "base" });
  }
  (run.attempts || []).forEach((a) => {
    const r = a.result || {};
    if (r.latency != null && r.resources != null) {
      pts.push({
        label: `#${a.number}`,
        x: r.resources,
        y: r.latency,
        kind: a.selected ? "win" : a.feasible ? "ok" : "over",
      });
    }
  });

  if (!pts.length) {
    svg.innerHTML = `<text x="210" y="75" text-anchor="middle" font-size="11" fill="#94a3b8">Waiting for measurements...</text>`;
    return;
  }

  const maxX = Math.max(cap * 1.1, ...pts.map((p) => p.x)) * 1.05;
  const maxY = Math.max(...pts.map((p) => p.y)) * 1.15;
  const padL = 36, padR = 14, padT = 14, padB = 24;
  const W = 420 - padL - padR;
  const H = 150 - padT - padB;
  const sx = (v) => padL + (v / maxX) * W;
  const sy = (v) => padT + H - (v / maxY) * H;

  const capX = sx(cap);
  let out = `
    <line x1="${padL}" y1="${padT + H}" x2="${420 - padR}" y2="${padT + H}" stroke="#cbd5e1" stroke-width="1" />
    <line x1="${padL}" y1="${padT}" x2="${padL}" y2="${padT + H}" stroke="#cbd5e1" stroke-width="1" />
    <line x1="${capX}" y1="${padT}" x2="${capX}" y2="${padT + H}" stroke="#ef4444" stroke-width="1.2" stroke-dasharray="4 3" />
    <text x="${capX - 4}" y="${padT + 10}" text-anchor="end" font-size="9" font-family="JetBrains Mono, monospace" fill="#ef4444">Cap ${cap.toLocaleString()}</text>
    <text x="${padL + W / 2}" y="145" text-anchor="middle" font-size="9" fill="#64748b">Chip Size (Gates) →</text>
    <text x="10" y="${padT + H / 2}" text-anchor="middle" font-size="9" fill="#64748b" transform="rotate(-90 10 ${padT + H / 2})">Cycles</text>
  `;

  pts.forEach((p) => {
    const cx = sx(p.x), cy = sy(p.y);
    const color = p.kind === "win" ? "#10b981" : p.kind === "over" ? "#f59e0b" : p.kind === "base" ? "#94a3b8" : "#3b82f6";
    if (p.kind === "win") {
      out += `<circle cx="${cx}" cy="${cy}" r="8" fill="#10b981" fill-opacity="0.2" />`;
    }
    out += `<circle cx="${cx}" cy="${cy}" r="${p.kind === "win" ? 5 : 4}" fill="${color}" stroke="#ffffff" stroke-width="1.5" />`;
    out += `<text x="${cx}" y="${cy - 7}" text-anchor="middle" font-size="9" font-family="JetBrains Mono, monospace" fill="#334155">${p.label}</text>`;
  });

  svg.innerHTML = out;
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

  box.innerHTML = attempts.map((att) => {
    const p = att.proposal || {};
    const r = att.result || {};
    const badge = att.selected
      ? `<span class="px-2 py-0.5 rounded-full text-[10px] font-semibold bg-emerald-50 text-emerald-700 border border-emerald-200">Winner</span>`
      : att.feasible
      ? `<span class="px-2 py-0.5 rounded-full text-[10px] font-medium bg-blue-50 text-blue-700 border border-blue-200">Feasible</span>`
      : `<span class="px-2 py-0.5 rounded-full text-[10px] font-medium bg-amber-50 text-amber-700 border border-amber-200">Over Cap</span>`;

    const summary = p.hypothesis ? escapeHtml(p.hypothesis) : `Tried ${p.lanes || 1} lanes (${p.topology || "ripple"})`;
    const interp = att.benchmarker && att.benchmarker.interpretation ? escapeHtml(att.benchmarker.interpretation) : "";

    return `
      <div class="p-3 rounded-lg border border-slate-200 bg-slate-50/50 flex flex-col sm:flex-row sm:items-center justify-between gap-2">
        <div class="space-y-0.5">
          <div class="flex items-center gap-2">
            <span class="font-mono text-xs font-semibold text-slate-900">#${att.number}</span>
            <span class="text-xs font-medium text-slate-800">${p.lanes || 1}L · ${p.topology || "ripple"} · ${p.storage_mode || "mux"} · ${p.adder_type || "behavioral"}${p.pipelined ? " · pipe" : ""}</span>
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
      <td>${base.latency ?? 16}</td><td>${base.logic_depth ?? "—"}</td>
      <td>${base.resources != null ? Number(base.resources).toLocaleString() : "—"}</td>
      <td class="py-2 text-right">Reference</td>
    </tr>
  `);
  (run.attempts || []).forEach((att) => {
    const p = att.proposal || {};
    const r = att.result || {};
    const status = att.selected
      ? `<span class="text-emerald-600 font-semibold">Winner</span>`
      : att.feasible
      ? `<span class="text-blue-600">Feasible</span>`
      : `<span class="text-amber-600">Over Cap</span>`;
    rows.push(`
      <tr>
        <td class="py-2 font-semibold">#${att.number}</td>
        <td>${p.lanes ?? "—"}</td>
        <td>${p.topology || "ripple"}</td>
        <td>${p.pipelined ? "true" : "false"}</td>
        <td>${p.storage_mode || "mux"}</td>
        <td>${p.adder_type || "behavioral"}</td>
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
  const attempts = run.attempts || [];
  const win = attempts.find((a) => a.selected) || attempts[attempts.length - 1];
  const p = (win && win.proposal) || {};
  el("rtl-code").textContent = `// Selected Configuration:
// lanes=${p.lanes || 1}, topology=${p.topology || "ripple"}, pipelined=${Boolean(p.pipelined)}, storage=${p.storage_mode || "mux"}, adder=${p.adder_type || "behavioral"}
// Candidate Hash: ${(run.selected && run.selected.candidate_hash) || "—"}`;
}

// Initial boot
loadRuns(true);
