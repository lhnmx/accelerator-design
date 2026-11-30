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
    document.querySelectorAll(".goal-pill").forEach((b) => b.classList.remove("active"));
    btn.classList.add("active");
    selectedGoal = btn.dataset.goal || "min-latency";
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
        length: 16,
        candidates: 6,
      }),
    });
    const data = await res.json();
    if (data.error) throw new Error(data.error);
    selectedStepKey = null;
    setStatus("Running...", "bg-blue-500 animate-pulse");
    updateLiveBanner({ running: true, status: "running", phase: "baseline", phase_detail: "Starting subprocess..." });
    startPolling();
  } catch (err) {
    setStatus(err.message || "Error", "bg-red-500");
    updateLiveBanner({ running: false, status: "failed", error: err.message });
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

function updateLiveBanner(st) {
  const banner = el("live-banner");
  const errBox = el("live-error");
  if (!banner) return;

  if (!st || (st.status === "idle" && !st.running)) {
    banner.classList.add("hidden");
    return;
  }

  banner.classList.remove("hidden");
  el("live-run-id").textContent = st.run_id ? `Run: ${st.run_id}` : "";

  if (st.status === "failed") {
    el("live-dot").className = "h-2.5 w-2.5 rounded-full bg-red-500";
    el("live-title").textContent = "Run Failed";
    el("live-detail").textContent = "";
    errBox.classList.remove("hidden");
    errBox.textContent = st.error || "Unknown error";
  } else if (!st.running && st.status === "completed") {
    el("live-dot").className = "h-2.5 w-2.5 rounded-full bg-emerald-500";
    el("live-title").textContent = "Run Completed";
    el("live-detail").textContent = "All results verified.";
    errBox.classList.add("hidden");
  } else {
    el("live-dot").className = "h-2.5 w-2.5 rounded-full bg-blue-500 animate-ping";
    el("live-title").textContent = "Live Execution";
    el("live-detail").textContent = st.phase_detail || "Working...";
    errBox.classList.add("hidden");
  }

  const activePhase = st.phase || "baseline";
  document.querySelectorAll("#live-stages .stage-chip").forEach((chip) => {
    const isThis = chip.dataset.stage === activePhase && st.running;
    if (isThis) {
      chip.className = "stage-chip px-2.5 py-1.5 rounded-md bg-blue-50 border border-blue-400 text-blue-700 text-center font-semibold animate-pulse";
    } else {
      chip.className = "stage-chip px-2.5 py-1.5 rounded-md bg-zinc-100 border border-zinc-200 text-zinc-500 text-center";
    }
  });
}

function startPolling() {
  if (pollTimer) clearInterval(pollTimer);
  pollTimer = setInterval(async () => {
    try {
      const sRes = await fetch("/api/status");
      const st = await sRes.json();
      updateLiveBanner(st);
      if (st.run_id && st.run_id !== currentRunId) {
        currentRunId = st.run_id;
        selectedStepKey = null;
      }
      await loadRuns(false);
      if (!st.running) {
        clearInterval(pollTimer);
        pollTimer = null;
        setStatus(st.status === "failed" ? "Failed" : "Ready", st.status === "failed" ? "bg-red-500" : "bg-emerald-500");
        await loadRuns(true);
      }
    } catch (_) {}
  }, 800);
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
  const speedDelta = el("kpi-speed-delta");
  if (bestLat != null) {
    el("kpi-speed").textContent = `${(baseLat / bestLat).toFixed(1)}×`;
    el("kpi-speed-sub").textContent = `${bestLat} cycles (was ${baseLat})`;
    if (speedDelta) {
      const saved = baseLat - bestLat;
      speedDelta.textContent = saved > 0 ? `-${saved}c` : "0c";
      speedDelta.classList.remove("hidden");
    }
  } else {
    el("kpi-speed").textContent = "—";
    el("kpi-speed-sub").textContent = `Baseline ${baseLat}c`;
    if (speedDelta) speedDelta.classList.add("hidden");
  }

  const depthDelta = el("kpi-depth-delta");
  if (selected.logic_depth != null) {
    el("kpi-depth").textContent = `${selected.logic_depth}`;
    el("kpi-depth-sub").textContent = selected.effective_delay != null ? `Delay: ${selected.effective_delay.toLocaleString()}` : "Logic depth";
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
    const pct = Math.min(100, Math.round((selected.resources / cap) * 100));
    el("kpi-size").textContent = Number(selected.resources).toLocaleString();
    el("kpi-size-pct").textContent = `${pct}% of ${Number(cap).toLocaleString()}`;
    el("kpi-size-bar").style.width = `${pct}%`;
    el("kpi-size-bar").className = `h-full rounded-full transition-all ${pct > 100 ? "bg-amber-500" : "bg-zinc-800"}`;
  } else {
    el("kpi-size").textContent = "—";
    el("kpi-size-pct").textContent = "";
    el("kpi-size-bar").style.width = "0%";
  }

  const passed = selected.status === "pass";
  el("kpi-status").textContent = passed ? "Pass" : (run.status || "Pending");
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
    <div class="p-2 rounded-lg border ${isChanged ? "border-blue-400 bg-blue-50/40" : "border-zinc-200 bg-zinc-50/70"}">
      <div class="text-[10px] text-zinc-400 uppercase font-medium">${name}</div>
      <div class="text-xs font-mono font-semibold text-zinc-900 mt-0.5">${val}</div>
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

  const ledColor = c.selected ? "#10b981" : c.feasible === false ? "#f59e0b" : "#3b82f6";

  // Unified monochrome ceramic IC package & etched silicon die (viewBox 760 x 250)
  let svg = `
    <defs>
      <pattern id="die-grid" width="16" height="16" patternUnits="userSpaceOnUse">
        <path d="M 16 0 L 0 0 0 16" fill="none" stroke="#e4e4e7" stroke-width="0.6" />
      </pattern>
      <linearGradient id="metal-pin" x1="0" y1="0" x2="1" y2="0">
        <stop offset="0%" stop-color="#d4d4d8"/>
        <stop offset="50%" stop-color="#f4f4f5"/>
        <stop offset="100%" stop-color="#a1a1aa"/>
      </linearGradient>
    </defs>
  `;

  // Top & Bottom Brushed-Metal IC Pins
  for (let i = 0; i < 14; i++) {
    const px = 110 + i * 42;
    svg += `<rect x="${px}" y="6" width="14" height="14" rx="2" fill="url(#metal-pin)" stroke="#a1a1aa" stroke-width="0.6" />`;
    svg += `<rect x="${px}" y="230" width="14" height="14" rx="2" fill="url(#metal-pin)" stroke="#a1a1aa" stroke-width="0.6" />`;
  }

  // Left Input Pins + Labels
  const leftPins = [
    { y: 50, label: "clk" },
    { y: 80, label: "rst" },
    { y: 110, label: "start" },
    { y: 150, label: "a[8N]" },
    { y: 190, label: "b[8N]" },
  ];
  leftPins.forEach((p) => {
    svg += `<rect x="18" y="${p.y}" width="26" height="12" rx="2" fill="url(#metal-pin)" stroke="#a1a1aa" stroke-width="0.6" />`;
    svg += `<text x="52" y="${p.y + 9}" font-size="8" font-family="JetBrains Mono, monospace" fill="#52525b">${p.label}</text>`;
  });

  // Right Output Pins + Labels
  const rightPins = [
    { y: 70, label: "busy" },
    { y: 115, label: "done" },
    { y: 170, label: "result[31:0]" },
  ];
  rightPins.forEach((p) => {
    svg += `<rect x="716" y="${p.y}" width="26" height="12" rx="2" fill="url(#metal-pin)" stroke="#a1a1aa" stroke-width="0.6" />`;
    svg += `<text x="708" y="${p.y + 9}" text-anchor="end" font-size="8" font-family="JetBrains Mono, monospace" fill="#52525b">${p.label}</text>`;
  });

  // Ceramic IC Package & Etched Silicon Die
  svg += `
    <rect x="44" y="20" width="672" height="210" rx="12" fill="#ffffff" stroke="#a1a1aa" stroke-width="1.5" />
    <circle cx="60" cy="36" r="4.5" fill="#f4f4f5" stroke="#a1a1aa" stroke-width="1" />
    <circle cx="700" cy="36" r="4" fill="${ledColor}" />
    <rect x="86" y="32" width="566" height="186" rx="8" fill="#fafafa" stroke="#d4d4d8" stroke-width="1.2" />
    <rect x="86" y="32" width="566" height="186" rx="8" fill="url(#die-grid)" />
    <text x="96" y="46" font-size="8" font-family="JetBrains Mono, monospace" fill="#71717a">DOT_PRODUCT_IC · ${lanes}L · ${topo.toUpperCase()}</text>
  `;

  // Helper for block colors: neutral zinc by default, crisp cobalt blue (#2563eb) when changed
  const blk = (isChanged) => ({
    stroke: isChanged ? "#2563eb" : "#d4d4d8",
    bg: isChanged ? "#eff6ff" : "#ffffff",
    accent: isChanged ? "#2563eb" : "#52525b",
    cellBg: isChanged ? "#dbeafe" : "#f4f4f5",
    cellStroke: isChanged ? "#3b82f6" : "#d4d4d8",
    wire: isChanged ? "#2563eb" : "#a1a1aa",
  });

  // Block 1: Input Buffer (x: 98..194)
  const b1 = blk(ch.storage);
  svg += `
    <rect x="98" y="56" width="96" height="148" rx="6" fill="${b1.bg}" stroke="${b1.stroke}" stroke-width="${ch.storage ? 1.8 : 1.2}" />
    <text x="146" y="72" text-anchor="middle" font-size="9" font-weight="600" font-family="Inter, sans-serif" fill="#18181b">INPUT BUFFER</text>
    <text x="146" y="85" text-anchor="middle" font-size="8" font-family="JetBrains Mono, monospace" fill="${b1.accent}">${storageMode === "shift" ? "SHIFT REG" : "INDEX MUX"}</text>
  `;
  for (let i = 0; i < 4; i++) {
    const ry = 99 + i * 22;
    svg += `<rect x="110" y="${ry}" width="72" height="14" rx="2" fill="${b1.cellBg}" stroke="${b1.cellStroke}" />`;
    if (storageMode === "shift" && i < 3) {
      svg += `<path d="M 146 ${ry + 14} L 146 ${ry + 22}" stroke="${b1.accent}" stroke-width="1.2" />`;
    }
  }
  svg += `<text x="146" y="195" text-anchor="middle" font-size="8" font-family="JetBrains Mono, monospace" fill="#71717a">${storageMode === "shift" ? `>> ${8 * lanes}b/cyc` : `idx += ${lanes}`}</text>`;

  // Interconnect: Buffer -> MAC Array
  svg += `<line x1="194" y1="130" x2="218" y2="130" stroke="${b1.wire}" stroke-width="1.8" class="signal-trace" />`;

  // Block 2: Parallel MAC Array (x: 218..364)
  const b2 = blk(ch.lanes);
  svg += `
    <rect x="218" y="54" width="146" height="152" rx="6" fill="${b2.bg}" stroke="${b2.stroke}" stroke-width="${ch.lanes ? 1.8 : 1.2}" />
    <text x="291" y="70" text-anchor="middle" font-size="9" font-weight="600" font-family="Inter, sans-serif" fill="#18181b">MAC ARRAY (×${lanes})</text>
  `;
  const cellsToDraw = Math.min(lanes, 16);
  const cols = lanes === 1 ? 1 : lanes <= 4 ? 2 : 4;
  const rows = Math.ceil(cellsToDraw / cols);
  const cellW = Math.floor(120 / cols) - 4;
  const cellH = Math.min(23, Math.floor(106 / rows) - 4);
  for (let i = 0; i < cellsToDraw; i++) {
    const r = Math.floor(i / cols);
    const col = i % cols;
    const cx = 232 + col * (cellW + 4);
    const cy = 81 + r * (cellH + 4);
    svg += `
      <rect x="${cx}" y="${cy}" width="${cellW}" height="${cellH}" rx="3" fill="${b2.cellBg}" stroke="${b2.cellStroke}" stroke-width="1" />
      <text x="${cx + cellW / 2}" y="${cy + cellH / 2 + 3}" text-anchor="middle" font-size="8" font-family="JetBrains Mono, monospace" fill="${b2.accent}">×</text>
    `;
  }
  svg += `<text x="291" y="198" text-anchor="middle" font-size="8" font-family="JetBrains Mono, monospace" fill="#71717a">${lanes > 16 ? `+${lanes - 16} more lanes` : "8b × 8b signed"}</text>`;

  // Interconnect: MAC -> Adder
  svg += `<line x1="364" y1="130" x2="388" y2="130" stroke="${b2.wire}" stroke-width="1.8" class="signal-trace" />`;

  // Block 3: Adder Network (x: 388..524)
  const b3 = blk(ch.topo || ch.adder);
  const addLabel = lanes === 1 ? "PASS-THRU" : adderType === "carry_save" ? "CARRY-SAVE" : topo === "tree" ? "ADDER TREE" : "RIPPLE CHAIN";
  svg += `
    <rect x="388" y="54" width="136" height="152" rx="6" fill="${b3.bg}" stroke="${b3.stroke}" stroke-width="${ch.topo || ch.adder ? 1.8 : 1.2}" />
    <text x="456" y="70" text-anchor="middle" font-size="9" font-weight="600" font-family="Inter, sans-serif" fill="#18181b">${addLabel}</text>
  `;
  if (lanes === 1) {
    svg += `<line x1="400" y1="130" x2="512" y2="130" stroke="${b3.accent}" stroke-width="1.8" />`;
  } else if (adderType === "carry_save") {
    svg += `
      <rect x="404" y="88" width="104" height="28" rx="4" fill="${b3.cellBg}" stroke="${b3.cellStroke}" />
      <text x="456" y="106" text-anchor="middle" font-size="8.5" font-family="JetBrains Mono, monospace" fill="${b3.accent}">3:2 CSA TREE</text>
      <line x1="456" y1="116" x2="456" y2="138" stroke="${b3.accent}" stroke-width="1.4" />
      <rect x="414" y="138" width="84" height="26" rx="4" fill="${b3.cellBg}" stroke="${b3.cellStroke}" />
      <text x="456" y="155" text-anchor="middle" font-size="8.5" font-family="JetBrains Mono, monospace" fill="${b3.accent}">FINAL CPA +</text>
    `;
  } else if (topo === "tree") {
    const lvl1 = [92, 118, 144, 170];
    const lvl2 = [105, 157];
    lvl1.forEach((y, i) => {
      svg += `<line x1="418" y1="${y}" x2="456" y2="${lvl2[Math.floor(i / 2)]}" stroke="${b3.cellStroke}" stroke-width="1.2" />`;
      svg += `<circle cx="418" cy="${y}" r="7" fill="${b3.cellBg}" stroke="${b3.cellStroke}" />`;
    });
    lvl2.forEach((y) => {
      svg += `<line x1="456" y1="${y}" x2="494" y2="131" stroke="${b3.cellStroke}" stroke-width="1.3" />`;
      svg += `<circle cx="456" cy="${y}" r="8" fill="${b3.cellBg}" stroke="${b3.cellStroke}" />`;
    });
    svg += `<circle cx="494" cy="131" r="9" fill="${b3.cellBg}" stroke="${b3.cellStroke}" /><text x="494" y="134" text-anchor="middle" font-size="9" fill="${b3.accent}">+</text>`;
  } else {
    for (let i = 0; i < 4; i++) {
      const cx = 408 + i * 32;
      if (i > 0) svg += `<line x1="${cx - 22}" y1="130" x2="${cx - 10}" y2="130" stroke="${b3.cellStroke}" stroke-width="1.4" />`;
      svg += `<circle cx="${cx}" cy="130" r="9" fill="${b3.cellBg}" stroke="${b3.cellStroke}" /><text x="${cx}" y="133" text-anchor="middle" font-size="9" fill="${b3.accent}">+</text>`;
    }
  }
  svg += `<text x="456" y="198" text-anchor="middle" font-size="8" font-family="JetBrains Mono, monospace" fill="#71717a">${c.logic_depth ? `depth = ${c.logic_depth}` : "32-bit partial"}</text>`;

  // Interconnect: Adder -> Pipeline
  const b4 = blk(ch.pipe);
  svg += `<line x1="524" y1="130" x2="542" y2="130" stroke="${b3.wire}" stroke-width="1.8" class="signal-trace" />`;

  // Block 4: Pipeline Register (x: 542..574)
  if (pipelined) {
    svg += `
      <rect x="542" y="66" width="32" height="128" rx="4" fill="${b4.bg}" stroke="${ch.pipe ? "#2563eb" : "#71717a"}" stroke-width="${ch.pipe ? 1.8 : 1.3}" />
      <polygon points="552,186 564,186 558,176" fill="none" stroke="${b4.accent}" stroke-width="1.2" />
      <text x="558" y="132" text-anchor="middle" font-size="8" font-family="JetBrains Mono, monospace" fill="#18181b" transform="rotate(-90 558 132)">DFF PIPE</text>
    `;
  } else {
    svg += `
      <rect x="542" y="111" width="32" height="38" rx="4" fill="#f4f4f5" stroke="#d4d4d8" stroke-dasharray="3 2" />
      <line x1="542" y1="130" x2="574" y2="130" stroke="#a1a1aa" stroke-width="1.5" stroke-dasharray="3 2" />
    `;
  }

  // Interconnect: Pipeline -> Accumulator
  svg += `<line x1="574" y1="130" x2="590" y2="130" stroke="${b4.wire}" stroke-width="1.8" class="signal-trace" />`;

  // Block 5: 32-bit Accumulator (x: 590..644)
  svg += `
    <rect x="590" y="70" width="54" height="120" rx="6" fill="#ffffff" stroke="#d4d4d8" stroke-width="1.2" />
    <text x="617" y="123" text-anchor="middle" font-size="9" font-weight="600" font-family="Inter, sans-serif" fill="#18181b">ACC</text>
    <text x="617" y="139" text-anchor="middle" font-size="8" font-family="JetBrains Mono, monospace" fill="#71717a">32-bit</text>
  `;

  return svg;
}

// -------------------------------------------------------------
// Visual Trade-off Chart (Cycles vs. Gates + Pareto + Tooltip)
// -------------------------------------------------------------
function renderTradeoffChart(run) {
  const svg = el("tradeoff-svg");
  const tooltip = el("chart-tooltip");
  const cap = run.resource_cap || 8880;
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
  const padL = 36, padR = 14, padT = 16, padB = 28;
  const W = 420 - padL - padR;
  const H = 220 - padT - padB;
  const sx = (v) => padL + (v / maxX) * W;
  const sy = (v) => padT + H - (v / maxY) * H;

  const capX = sx(cap);
  let out = "";
  for (let g = 1; g <= 3; g++) {
    const gy = padT + (H * g) / 4;
    out += `<line x1="${padL}" y1="${gy}" x2="${420 - padR}" y2="${gy}" stroke="#f4f4f5" stroke-width="1" />`;
  }

  out += `
    <line x1="${padL}" y1="${padT + H}" x2="${420 - padR}" y2="${padT + H}" stroke="#d4d4d8" stroke-width="1" />
    <line x1="${padL}" y1="${padT}" x2="${padL}" y2="${padT + H}" stroke="#d4d4d8" stroke-width="1" />
    <line x1="${capX}" y1="${padT}" x2="${capX}" y2="${padT + H}" stroke="#ef4444" stroke-width="1.2" stroke-dasharray="4 3" />
    <text x="${capX - 4}" y="${padT + 10}" text-anchor="end" font-size="9" font-family="JetBrains Mono, monospace" fill="#ef4444">Cap ${cap.toLocaleString()}</text>
    <text x="${padL + W / 2}" y="212" text-anchor="middle" font-size="9" fill="#71717a">Chip Size (Gates) →</text>
    <text x="12" y="${padT + H / 2}" text-anchor="middle" font-size="9" fill="#71717a" transform="rotate(-90 12 ${padT + H / 2})">Cycles</text>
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
      <tr class="${att.selected ? "bg-emerald-50/50" : "hover:bg-slate-50/80"} transition">
        <td class="py-2 pl-2 font-semibold">#${att.number}</td>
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
fetch("/api/status").then((r) => r.json()).then((st) => {
  updateLiveBanner(st);
  if (st.running) {
    setStatus("Running...", "bg-blue-500 animate-pulse");
    startPolling();
  }
}).catch(() => {});
