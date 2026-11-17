// Minimalist Agent Communication Feed & Hardware Architecture Visualizer

let currentRunId = null;
let currentRunData = null;
let pollTimer = null;
let runsList = [];

// DOM Elements
const runSelect = document.getElementById("run-select");
const refreshBtn = document.getElementById("refresh-btn");
const refreshIcon = document.getElementById("refresh-icon");
const headerStatusDot = document.getElementById("header-status-dot");
const headerStatusText = document.getElementById("header-status-text");

const summaryMeta = document.getElementById("summary-meta");
const summaryPerf = document.getElementById("summary-perf");

const feedContainer = document.getElementById("feed-container");
const candidateTableBody = document.getElementById("candidate-table-body");

// Tabs
const tabFeed = document.getElementById("tab-feed");
const tabArch = document.getElementById("tab-arch");
const tabTable = document.getElementById("tab-table");

const viewFeed = document.getElementById("view-feed");
const viewArch = document.getElementById("view-arch");
const viewTable = document.getElementById("view-table");

// Architecture elements
const archCandidateSelect = document.getElementById("arch-candidate-select");
const archLanesVal = document.getElementById("arch-lanes-val");
const archLatencyVal = document.getElementById("arch-latency-val");
const archCellsVal = document.getElementById("arch-cells-val");
const archDiagramTitle = document.getElementById("arch-diagram-title");
const svgDiagramContainer = document.getElementById("svg-diagram-container");
const verilogCodeView = document.getElementById("verilog-code-view");
const copyRtlBtn = document.getElementById("copy-rtl-btn");

// Hashes
const hashConfig = document.getElementById("hash-config");
const hashTemplate = document.getElementById("hash-template");
const hashDigest = document.getElementById("hash-digest");

// Tab Switching
function setTab(activeTab, activeView) {
  [tabFeed, tabArch, tabTable].forEach((t) => {
    t.className = "px-3 py-1 rounded-md text-neutral-400 hover:text-white transition";
  });
  activeTab.className = "px-3 py-1 rounded-md bg-neutral-800 text-white transition";

  [viewFeed, viewArch, viewTable].forEach((v) => v.classList.add("hidden"));
  activeView.classList.remove("hidden");
}

tabFeed.addEventListener("click", () => setTab(tabFeed, viewFeed));
tabArch.addEventListener("click", () => {
  setTab(tabArch, viewArch);
  renderSelectedArchitecture();
});
tabTable.addEventListener("click", () => setTab(tabTable, viewTable));

// Helpers
function escapeHtml(text) {
  if (text == null) return "";
  const div = document.createElement("div");
  div.textContent = String(text);
  return div.innerHTML;
}

function formatHash(h) {
  if (!h || typeof h !== "string") return "—";
  return h.slice(0, 10) + "..." + h.slice(-6);
}

// Generate SystemVerilog text for a given lane count
function renderVerilogTemplate(lanes, N = 16) {
  return `\`timescale 1ns/1ps
// Parameterized dot-product accelerator; ${lanes} MAC lane(s) in parallel.
module dot_product #(parameter integer N = ${N}) (
    input  wire                 clk, reset, start,
    input  wire [8*N-1:0]        a, b,
    output reg                  busy, done,
    output reg signed [31:0]    result
);
    localparam integer LANES = ${lanes};

    reg [8*N-1:0] a_saved, b_saved;
    integer index;
    reg signed [31:0] accumulator;
    wire signed [31:0] sums [0:LANES];
    assign sums[0] = 0;

    genvar g;
    generate for (g=0; g<LANES; g=g+1) begin: lane
        wire signed [7:0] av = (index+g < N) ? a_saved[8*(index+g) +: 8] : 8'sd0;
        wire signed [7:0] bv = (index+g < N) ? b_saved[8*(index+g) +: 8] : 8'sd0;
        wire signed [15:0] product = av * bv;
        assign sums[g+1] = sums[g] + {{16{product[15]}}, product};
    end endgenerate

    wire signed [31:0] partial = sums[LANES];

    always @(posedge clk) begin
        if (reset) begin
            busy <= 0; done <= 0; result <= 0;
            a_saved <= 0; b_saved <= 0; index <= 0; accumulator <= 0;
        end else begin
            done <= 0;
            if (busy) begin
                accumulator <= accumulator + partial;
                if (index + LANES >= N) begin
                    result <= accumulator + partial;
                    busy <= 0;
                    done <= 1;
                end else index <= index + LANES;
            end else if (start) begin
                a_saved <= a; b_saved <= b; index <= 0;
                accumulator <= 0; busy <= 1;
            end
        end
    end
endmodule`;
}

// Load Run List
async function loadRuns() {
  try {
    const res = await fetch("/api/runs");
    if (!res.ok) throw new Error("Failed to load runs");
    const data = await res.json();
    runsList = data.runs || [];

    runSelect.innerHTML = "";
    if (runsList.length === 0) {
      runSelect.innerHTML = '<option value="" disabled selected>No runs found in build/</option>';
      renderEmpty();
      return;
    }

    runsList.forEach((r) => {
      const opt = document.createElement("option");
      opt.value = r.run_id;
      const statusIcon = r.status === "completed" ? "✓" : r.status === "running" ? "●" : "✕";
      opt.textContent = `${statusIcon} ${r.team} / ${r.run_id}`;
      runSelect.appendChild(opt);
    });

    const active = runsList.find((r) => r.status === "running");
    const target = active ? active.run_id : runsList[0].run_id;

    if (!currentRunId || !runsList.some((r) => r.run_id === currentRunId)) {
      currentRunId = target;
    }
    runSelect.value = currentRunId;
    await loadRunDetails(currentRunId);
  } catch (err) {
    console.error("Error loading runs:", err);
  }
}

// Load Details for Selected Run
async function loadRunDetails(runId) {
  if (!runId) return;

  refreshIcon.classList.add("animate-spin");
  setTimeout(() => refreshIcon.classList.remove("animate-spin"), 500);

  try {
    const res = await fetch(`/api/runs/${encodeURIComponent(runId)}`);
    if (!res.ok) throw new Error(`Run ${runId} not found`);
    const run = await res.json();
    currentRunData = run;
    render(run);

    if (run.status === "running") {
      headerStatusDot.innerHTML = '<span class="h-2 w-2 rounded-full bg-emerald-400 animate-ping mr-1"></span>Running';
      headerStatusDot.className = "inline-flex items-center gap-1 text-xs text-emerald-400 font-medium";
      if (!pollTimer) {
        pollTimer = setInterval(() => loadRunDetails(currentRunId), 2000);
      }
    } else {
      headerStatusDot.innerHTML = run.status === "completed"
        ? '<span class="h-2 w-2 rounded-full bg-neutral-500"></span>Completed'
        : `<span class="h-2 w-2 rounded-full bg-rose-500"></span>${escapeHtml(run.status)}`;
      headerStatusDot.className = "inline-flex items-center gap-1.5 text-xs text-neutral-400 font-medium";
      if (pollTimer) {
        clearInterval(pollTimer);
        pollTimer = null;
      }
    }
  } catch (err) {
    console.error("Failed to load run:", err);
  }
}

function renderEmpty() {
  headerStatusDot.innerHTML = '<span class="h-2 w-2 rounded-full bg-neutral-600"></span>Idle';
  summaryMeta.innerHTML = '<span>No runs available</span>';
  summaryPerf.innerHTML = '';
  feedContainer.innerHTML = `
    <div class="py-16 text-center text-neutral-500">
      <p class="text-sm">No run artifacts found in <code>build/</code>.</p>
      <p class="text-xs text-neutral-600 mt-1">Click <strong>▶ Run Session</strong> to start a live multi-agent learning session.</p>
    </div>
  `;
}

function render(run) {
  const config = run.config || {};
  const baseline = run.baseline || {};
  const selected = run.selected || {};
  const attempts = run.attempts || [];
  const usage = run.usage || {};

  // Summary bar: Meta
  summaryMeta.innerHTML = `
    <span class="text-neutral-300 font-sans font-medium">${escapeHtml(config.team || "team")}</span>
    <span class="text-neutral-600">/</span>
    <span>${escapeHtml(config.method || "four-agent")}</span>
    <span class="text-neutral-600">·</span>
    <span>N=${config.length || 16}</span>
    <span class="text-neutral-600">·</span>
    <span class="text-neutral-500">${attempts.length}/${config.candidate_limit || 0} attempts</span>
  `;

  // Summary bar: Performance
  let perfHtml = [];
  if (baseline.latency != null) {
    perfHtml.push(`<span>Baseline: <strong class="text-neutral-300 font-mono">${baseline.latency}c</strong></span>`);
  }
  if (selected.latency != null) {
    const baseLat = baseline.latency || config.length;
    const speed = baseLat ? (baseLat / selected.latency).toFixed(1) + "x" : "";
    perfHtml.push(`<span>Best: <strong class="text-emerald-400 font-mono">${selected.latency}c</strong> <span class="text-neutral-500 text-[11px]">(${speed})</span></span>`);
  }
  if (selected.resources != null) {
    perfHtml.push(`<span>Area: <strong class="text-neutral-300 font-mono">${selected.resources}</strong> cells</span>`);
  }
  if (usage.accounted_tokens) {
    perfHtml.push(`<span>Tokens: <span class="font-mono text-neutral-400">${usage.accounted_tokens.toLocaleString()}</span></span>`);
  }
  summaryPerf.innerHTML = perfHtml.join('<span class="text-neutral-700">·</span>');

  // Hashes (Table Tab)
  hashConfig.textContent = formatHash(run.config_hash);
  hashTemplate.textContent = formatHash(run.search_space ? run.search_space.template_hash : null);
  hashDigest.textContent = formatHash(run.selection_digest);

  // Render Candidate Table Tab
  renderTable(attempts);

  // Update Architecture Candidate Selector options
  updateArchCandidateOptions(attempts, baseline);

  // Render Conversational Feed
  renderFeed(attempts, baseline);
}

function updateArchCandidateOptions(attempts, baseline) {
  const previousVal = archCandidateSelect.value;
  archCandidateSelect.innerHTML = "";

  const baseOpt = document.createElement("option");
  baseOpt.value = "baseline";
  baseOpt.textContent = `Baseline (1 Lane · ${baseline.latency || 16}c)`;
  archCandidateSelect.appendChild(baseOpt);

  attempts.forEach((att) => {
    const lanes = att.proposal ? att.proposal.lanes : 1;
    const lat = att.result && att.result.latency != null ? `${att.result.latency}c` : "—";
    const status = att.selected ? "★ Best" : att.repairable ? "Over-Cap" : "";
    const opt = document.createElement("option");
    opt.value = String(att.number);
    opt.textContent = `Attempt #${att.number}: ${lanes} Lanes (${lat}) ${status}`;
    archCandidateSelect.appendChild(opt);
  });

  if (previousVal && archCandidateSelect.querySelector(`option[value="${previousVal}"]`)) {
    archCandidateSelect.value = previousVal;
  } else if (attempts.length > 0) {
    // Select last attempt by default
    archCandidateSelect.value = String(attempts[attempts.length - 1].number);
  } else {
    archCandidateSelect.value = "baseline";
  }

  renderSelectedArchitecture();
}

function renderSelectedArchitecture() {
  if (!currentRunData) return;
  const config = currentRunData.config || {};
  const N = config.length || 16;
  const attempts = currentRunData.attempts || [];
  const baseline = currentRunData.baseline || {};

  const selVal = archCandidateSelect.value;
  let lanes = 1;
  let latency = baseline.latency || N;
  let cells = baseline.resources || 120;
  let title = "1 Lane Sequential Architecture (Baseline)";

  if (selVal !== "baseline") {
    const attNum = parseInt(selVal, 10);
    const target = attempts.find((a) => a.number === attNum);
    if (target) {
      lanes = target.proposal ? target.proposal.lanes : 1;
      latency = target.result && target.result.latency != null ? target.result.latency : Math.ceil(N / lanes);
      cells = target.result && target.result.resources != null ? target.result.resources : lanes * 35 + 80;
      title = `Attempt #${attNum} · ${lanes} Parallel MAC Lanes`;
    }
  }

  archLanesVal.textContent = lanes;
  archLatencyVal.textContent = `${latency} cycles`;
  archCellsVal.textContent = `${cells} cells`;
  archDiagramTitle.textContent = title;

  // Render SVG Diagram
  svgDiagramContainer.innerHTML = generateCircuitSvg(lanes, N, latency);

  // Render Verilog Source
  verilogCodeView.textContent = renderVerilogTemplate(lanes, N);
}

// Generate dynamic interactive SVG Circuit Block Diagram
function generateCircuitSvg(lanes, N, latency) {
  const displayLanes = Math.min(lanes, 8); // show up to 8 visually
  const isTruncated = lanes > 8;
  const svgWidth = 720;
  const svgHeight = 360;

  let laneBoxes = "";
  const startX = 60;
  const laneGap = Math.min(70, (svgWidth - 120) / (displayLanes + (isTruncated ? 1 : 0)));
  const boxWidth = 52;
  const boxHeight = 50;

  for (let i = 0; i < displayLanes; i++) {
    const x = startX + i * laneGap;
    const laneIdx = (isTruncated && i === displayLanes - 1) ? lanes - 1 : i;
    const label = (isTruncated && i === displayLanes - 1) ? `Lane ${lanes - 1}` : `Lane ${i}`;

    laneBoxes += `
      <!-- Lane ${laneIdx} -->
      <g transform="translate(${x}, 120)">
        <rect width="${boxWidth}" height="${boxHeight}" rx="6" fill="#1e1b4b" stroke="#6366f1" stroke-width="1.5" />
        <text x="${boxWidth/2}" y="20" fill="#a5b4fc" font-size="9" font-family="monospace" text-anchor="middle" font-weight="bold">${label}</text>
        <text x="${boxWidth/2}" y="36" fill="#818cf8" font-size="10" font-family="sans-serif" text-anchor="middle">A×B [8×8]</text>
        <!-- Wire from inputs -->
        <path d="M ${boxWidth/2} -35 L ${boxWidth/2} 0" stroke="#4f46e5" stroke-width="1.5" stroke-dasharray="3,3" />
        <!-- Wire to adder tree -->
        <path d="M ${boxWidth/2} ${boxHeight} L ${boxWidth/2} 85" stroke="#10b981" stroke-width="1.5" />
      </g>
    `;

    if (isTruncated && i === displayLanes - 2) {
      const ellipsisX = x + laneGap;
      laneBoxes += `
        <text x="${ellipsisX + 10}" y="150" fill="#64748b" font-size="16" font-family="monospace">···</text>
      `;
    }
  }

  return `
    <svg viewBox="0 0 ${svgWidth} ${svgHeight}" class="w-full h-auto max-w-2xl select-none">
      <defs>
        <marker id="arrow" viewBox="0 0 10 10" refX="5" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
          <path d="M 0 0 L 10 5 L 0 10 z" fill="#64748b" />
        </marker>
        <marker id="arrow-green" viewBox="0 0 10 10" refX="5" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
          <path d="M 0 0 L 10 5 L 0 10 z" fill="#10b981" />
        </marker>
      </defs>

      <!-- Input Registers (A & B) -->
      <rect x="40" y="20" width="${svgWidth - 80}" height="42" rx="8" fill="#0f172a" stroke="#334155" stroke-width="1.5" />
      <text x="${svgWidth / 2}" y="42" fill="#94a3b8" font-size="11" font-family="sans-serif" font-weight="bold" text-anchor="middle">
        INPUT CAPTURE REGISTERS: a_saved[${8*N-1}:0] &nbsp;|&nbsp; b_saved[${8*N-1}:0] &nbsp;(N=${N})
      </text>
      <text x="${svgWidth / 2}" y="55" fill="#64748b" font-size="9" font-family="monospace" text-anchor="middle">
        Captured on idle start · Slices routed to index + g lanes
      </text>

      <!-- Parallel Multiplier Lanes -->
      ${laneBoxes}

      <!-- Adder Reduction Stage -->
      <g transform="translate(40, 225)">
        <rect width="${svgWidth - 80}" height="36" rx="6" fill="#064e3b" stroke="#10b981" stroke-width="1.5" />
        <text x="${(svgWidth - 80)/2}" y="22" fill="#a7f3d0" font-size="10" font-family="monospace" text-anchor="middle" font-weight="bold">
          PARALLEL ADDER TREE (sums[0:LANES]) → 32-bit partial sum
        </text>
      </g>

      <!-- Wire from Adder to Accumulator -->
      <path d="M ${svgWidth / 2} 261 L ${svgWidth / 2} 280" stroke="#10b981" stroke-width="2" marker-end="url(#arrow-green)" />

      <!-- Accumulator & Output Register Stage -->
      <g transform="translate(${svgWidth / 2 - 140}, 285)">
        <rect width="280" height="52" rx="8" fill="#451a03" stroke="#f59e0b" stroke-width="1.5" />
        <text x="140" y="22" fill="#fde68a" font-size="11" font-family="sans-serif" font-weight="bold" text-anchor="middle">
          32-bit ACCUMULATOR &amp; RESULT
        </text>
        <text x="140" y="38" fill="#d97706" font-size="9" font-family="monospace" text-anchor="middle">
          Latency: ${latency} cycles · Done pulsed at completion
        </text>
      </g>

      <!-- Feedback loop arrow -->
      <path d="M ${svgWidth/2 + 140} 311 Q ${svgWidth - 30} 311 ${svgWidth - 30} 243 T ${svgWidth/2 + 100} 285" fill="none" stroke="#d97706" stroke-width="1.5" stroke-dasharray="3,3" />
      <text x="${svgWidth - 40}" y="275" fill="#d97706" font-size="8" font-family="monospace" text-anchor="end">accum + partial</text>
    </svg>
  `;
}

archCandidateSelect.addEventListener("change", renderSelectedArchitecture);

copyRtlBtn.addEventListener("click", () => {
  navigator.clipboard.writeText(verilogCodeView.textContent);
  copyRtlBtn.textContent = "Copied!";
  setTimeout(() => (copyRtlBtn.textContent = "Copy Verilog"), 1500);
});

function renderTable(attempts) {
  candidateTableBody.innerHTML = "";
  if (!attempts.length) {
    candidateTableBody.innerHTML = `<tr><td colspan="6" class="py-6 text-center text-neutral-500 font-sans">No attempts recorded</td></tr>`;
    return;
  }

  attempts.forEach((att) => {
    const row = document.createElement("tr");
    row.className = "hover:bg-neutral-800/30 transition";

    const lanes = att.proposal ? att.proposal.lanes : "—";
    const action = att.action ? att.action.action : "—";
    const lat = att.result && att.result.latency != null ? `${att.result.latency}c` : "—";
    const cells = att.result && att.result.resources != null ? att.result.resources : "—";

    let status = "";
    if (att.selected) {
      status = '<span class="text-emerald-400 font-medium font-sans">★ Incumbent</span>';
    } else if (att.feasible) {
      status = '<span class="text-neutral-400 font-sans">Feasible</span>';
    } else if (att.repairable) {
      status = '<span class="text-amber-400 font-sans">Over-Cap</span>';
    } else if (att.result && att.result.status === "pass") {
      status = '<span class="text-neutral-500 font-sans">Pass</span>';
    } else {
      status = '<span class="text-rose-400 font-sans">Fail</span>';
    }

    row.innerHTML = `
      <td class="py-2.5 px-4 text-neutral-400">#${att.number}</td>
      <td class="py-2.5 px-4 text-neutral-300 uppercase text-[11px] font-sans">${escapeHtml(action)}</td>
      <td class="py-2.5 px-4 text-purple-400">${lanes}</td>
      <td class="py-2.5 px-4 text-emerald-400">${lat}</td>
      <td class="py-2.5 px-4 text-neutral-300">${cells}</td>
      <td class="py-2.5 px-4 text-right text-xs">${status}</td>
    `;
    candidateTableBody.appendChild(row);
  });
}

function renderFeed(attempts, baseline) {
  feedContainer.innerHTML = "";

  // Baseline note at the top
  if (baseline && baseline.status) {
    const baseNotice = document.createElement("div");
    baseNotice.className = "text-xs text-neutral-500 font-mono border-b border-neutral-900 pb-4 mb-2 flex items-center justify-between";
    baseNotice.innerHTML = `
      <span>Baseline initialized: 1 lane · ${baseline.latency != null ? baseline.latency + ' cycles' : '—'} · ${baseline.resources != null ? baseline.resources + ' cells' : '—'}</span>
      <button class="text-indigo-400 hover:text-indigo-300 font-sans text-xs underline cursor-pointer" onclick="viewCandidateArch('baseline')">View 1-Lane Schematic →</button>
    `;
    feedContainer.appendChild(baseNotice);
  }

  if (!attempts.length) {
    const emptyMsg = document.createElement("div");
    emptyMsg.className = "py-12 text-center text-neutral-500 text-sm";
    emptyMsg.textContent = "Waiting for orchestrator to begin exploration...";
    feedContainer.appendChild(emptyMsg);
    return;
  }

  attempts.forEach((att) => {
    // Attempt divider
    const divider = document.createElement("div");
    divider.className = "attempt-divider";
    const actionKind = att.action ? att.action.action : "explore";
    divider.innerHTML = `
      <span class="text-[11px] font-medium text-neutral-500 uppercase tracking-wider font-mono">
        Attempt #${att.number} · ${escapeHtml(actionKind)}
      </span>
    `;
    feedContainer.appendChild(divider);

    const group = document.createElement("div");
    group.className = "space-y-4";

    const action = att.action || {};
    const proposal = att.proposal || {};
    const tester = att.tester || {};
    const result = att.result || {};
    const feedback = att.feedback || {};
    const benchmarker = att.benchmarker || {};

const BOT_AVATARS = {
  orchestrator: `
    <svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
      <path d="M12 2L3 7v9l9 5 9-5V7l-9-5z" fill="#1e3a8a" fill-opacity="0.4" stroke="#60a5fa" />
      <circle cx="12" cy="12" r="3" fill="#3b82f6" />
      <line x1="12" y1="2" x2="12" y2="9" stroke="#93c5fd" />
      <line x1="12" y1="15" x2="12" y2="21" stroke="#93c5fd" />
    </svg>
  `,
  designer: `
    <svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
      <rect x="4" y="4" width="16" height="16" rx="3.5" fill="#4c1d95" fill-opacity="0.4" stroke="#c084fc" />
      <rect x="8.5" y="8.5" width="7" height="7" rx="1.5" fill="#a855f7" fill-opacity="0.5" stroke="#e9d5ff" />
      <line x1="2" y1="9" x2="4" y2="9" stroke="#a855f7" /><line x1="2" y1="15" x2="4" y2="15" stroke="#a855f7" />
      <line x1="20" y1="9" x2="22" y2="9" stroke="#a855f7" /><line x1="20" y1="15" x2="22" y2="15" stroke="#a855f7" />
      <line x1="9" y1="2" x2="9" y2="4" stroke="#a855f7" /><line x1="15" y1="2" x2="15" y2="4" stroke="#a855f7" />
      <line x1="9" y1="20" x2="9" y2="22" stroke="#a855f7" /><line x1="15" y1="20" x2="15" y2="22" stroke="#a855f7" />
    </svg>
  `,
  tester: `
    <svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
      <circle cx="12" cy="12" r="9" fill="#064e3b" fill-opacity="0.4" stroke="#34d399" />
      <line x1="12" y1="3" x2="12" y2="21" stroke="#10b981" />
      <line x1="3" y1="12" x2="21" y2="12" stroke="#10b981" />
      <circle cx="12" cy="12" r="5" stroke="#6ee7b7" stroke-dasharray="2,2" />
      <circle cx="15.5" cy="8.5" r="1.5" fill="#34d399" stroke="none" />
    </svg>
  `,
  evaluator: `
    <svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
      <polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2" fill="#78350f" fill-opacity="0.4" stroke="#fbbf24" />
    </svg>
  `,
  benchmarker: `
    <svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
      <path d="M12 2a10 10 0 0 0-10 10c0 3.5 1.8 6.5 4.5 8.3L8 18a7 7 0 1 1 8 0l1.5 2.3A10 10 0 0 0 12 2z" fill="#164e63" fill-opacity="0.4" stroke="#22d3ee" />
      <line x1="12" y1="12" x2="16" y2="8" stroke="#67e8f9" stroke-width="2.2" stroke-linecap="round" />
      <circle cx="12" cy="12" r="2" fill="#22d3ee" />
    </svg>
  `
};

    // 1. Orchestrator
    if (action.reason || action.action) {
      group.appendChild(createMessage({
        avatar: BOT_AVATARS.orchestrator,
        avatarBg: "bg-blue-950/70 border border-blue-500/30 text-blue-400 shadow-blue-500/10",
        name: "Orchestrator Bot",
        tag: action.action,
        tagColor: "bg-blue-950 text-blue-300 border-blue-800/50",
        text: action.reason
      }));
    }

    // 2. Designer
    if (proposal.lanes != null || proposal.hypothesis) {
      const laneTag = proposal.lanes != null ? `${proposal.lanes} lanes` : "";
      const msg = createMessage({
        avatar: BOT_AVATARS.designer,
        avatarBg: "bg-purple-950/70 border border-purple-500/30 text-purple-400 shadow-purple-500/10",
        name: "Designer Bot",
        tag: laneTag,
        tagColor: "bg-purple-950 text-purple-300 border-purple-800/50",
        text: proposal.hypothesis
      });

      // Quick link to architecture diagram
      const link = document.createElement("div");
      link.className = "mt-1.5";
      link.innerHTML = `<button class="text-[11px] text-purple-400 hover:text-purple-300 underline font-mono" onclick="viewCandidateArch('${att.number}')">⚡ View ${proposal.lanes}-Lane Circuit Schematic →</button>`;
      msg.querySelector(".msg-body").appendChild(link);

      group.appendChild(msg);
    }

    // 3. Tester
    if (tester.diagnosis || (tester.cases && tester.cases.length)) {
      const caseCount = tester.cases ? tester.cases.length : 0;
      const caseTag = caseCount ? `${caseCount} test vectors` : "";
      group.appendChild(createMessage({
        avatar: BOT_AVATARS.tester,
        avatarBg: "bg-emerald-950/70 border border-emerald-500/30 text-emerald-400 shadow-emerald-500/10",
        name: "Tester Bot",
        tag: caseTag,
        tagColor: "bg-emerald-950 text-emerald-300 border-emerald-800/50",
        text: tester.diagnosis
      }));
    }

    // 4. Hardware Evaluator
    if (result.status) {
      const isPass = result.status === "pass";
      const isBest = att.selected;
      const statusPill = isBest
        ? '<span class="text-emerald-400 font-medium">★ New Best</span>'
        : att.feasible
        ? '<span class="text-neutral-400">Feasible</span>'
        : att.repairable
        ? '<span class="text-amber-400">Exceeded Cap</span>'
        : `<span class="text-rose-400">${escapeHtml(result.status)}</span>`;

      const evalCard = document.createElement("div");
      evalCard.className = "msg-row pl-11";
      evalCard.innerHTML = `
        <div class="inline-flex flex-wrap items-center gap-3 text-xs font-mono bg-neutral-900 border border-neutral-800 px-3 py-1.5 rounded-lg text-neutral-300">
          <span class="text-neutral-500 font-sans text-[11px] flex items-center gap-1.5">
            <span class="inline-flex items-center justify-center">${BOT_AVATARS.evaluator}</span>
            <span>Evaluator Engine:</span>
          </span>
          <span><strong class="text-emerald-400 font-semibold">${result.latency != null ? result.latency + 'c' : '—'}</strong></span>
          <span class="text-neutral-600">·</span>
          <span>${result.resources != null ? result.resources + ' cells' : '—'}</span>
          <span class="text-neutral-600">·</span>
          <span class="font-sans text-[11px]">${statusPill}</span>
        </div>
      `;
      group.appendChild(evalCard);
    }

    // 5. Tester Failure/Repair Recommendation
    if (feedback.tester_diagnosis) {
      const diag = feedback.tester_diagnosis;
      const repairNotice = document.createElement("div");
      repairNotice.className = "msg-row pl-11";
      repairNotice.innerHTML = `
        <div class="w-full text-xs bg-amber-950/20 border-l-2 border-amber-500 text-neutral-300 p-3 rounded-r-lg space-y-1">
          <div class="text-[11px] font-semibold text-amber-400 uppercase tracking-wide flex items-center gap-1.5">
            ${BOT_AVATARS.tester}
            <span>Tester Repair Recommendation</span>
          </div>
          <p class="text-neutral-300">${escapeHtml(diag.diagnosis)}</p>
          <p class="text-amber-200/90 font-medium pt-1">${escapeHtml(diag.recommendation)}</p>
        </div>
      `;
      group.appendChild(repairNotice);
    }

    // 6. Benchmarker
    if (benchmarker.interpretation) {
      group.appendChild(createMessage({
        avatar: BOT_AVATARS.benchmarker,
        avatarBg: "bg-cyan-950/70 border border-cyan-500/30 text-cyan-400 shadow-cyan-500/10",
        name: "Benchmarker Bot",
        text: benchmarker.interpretation
      }));
    }

    feedContainer.appendChild(group);
  });
}

// Global helper to switch to architecture tab for an attempt
window.viewCandidateArch = function (val) {
  setTab(tabArch, viewArch);
  archCandidateSelect.value = String(val);
  renderSelectedArchitecture();
};

function createMessage({ avatar, avatarBg, name, tag, tagColor, text }) {
  const row = document.createElement("div");
  row.className = "msg-row";

  row.innerHTML = `
    <div class="msg-avatar ${avatarBg}">
      ${avatar}
    </div>
    <div class="msg-body">
      <div class="flex items-center gap-2 mb-1">
        <span class="text-xs font-semibold text-white">${escapeHtml(name)}</span>
        ${tag ? `<span class="text-[10px] px-1.5 py-0.5 rounded border ${tagColor || 'bg-neutral-800 text-neutral-400 border-neutral-700'} font-mono uppercase">${escapeHtml(tag)}</span>` : ''}
      </div>
      <div class="text-xs text-neutral-300 leading-relaxed break-words font-sans">
        ${escapeHtml(text || "")}
      </div>
    </div>
  `;

  return row;
}

// Event Listeners
runSelect.addEventListener("change", (e) => {
  currentRunId = e.target.value;
  loadRunDetails(currentRunId);
});

refreshBtn.addEventListener("click", () => {
  loadRuns();
});

// Modal Elements & Handlers
const openRunModalBtn = document.getElementById("open-run-modal-btn");
const closeRunModalBtn = document.getElementById("close-run-modal-btn");
const cancelRunBtn = document.getElementById("cancel-run-btn");
const confirmStartBtn = document.getElementById("confirm-start-btn");
const runModal = document.getElementById("run-modal");

const modalLength = document.getElementById("modal-length");
const modalCandidates = document.getElementById("modal-candidates");

openRunModalBtn.addEventListener("click", () => {
  runModal.classList.remove("hidden");
});

function closeModal() {
  runModal.classList.add("hidden");
}

closeRunModalBtn.addEventListener("click", closeModal);
cancelRunBtn.addEventListener("click", closeModal);

confirmStartBtn.addEventListener("click", async () => {
  const modeInput = document.querySelector('input[name="session-mode"]:checked');
  const mode = modeInput ? modeInput.value : "demo";
  const length = parseInt(modalLength.value, 10) || 16;
  const candidates = parseInt(modalCandidates.value, 10) || 3;

  confirmStartBtn.disabled = true;
  confirmStartBtn.textContent = "Starting...";

  try {
    const res = await fetch("/api/start-run", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ mode, length, candidates })
    });

    if (!res.ok) throw new Error("Failed to start session");
    const data = await res.json();

    closeModal();
    setTab(tabFeed, viewFeed);

    if (data.run_id) {
      currentRunId = data.run_id;
      await loadRuns();
      runSelect.value = currentRunId;
      await loadRunDetails(currentRunId);
    } else {
      setTimeout(loadRuns, 1000);
    }
  } catch (err) {
    alert("Could not start session: " + err.message);
  } finally {
    confirmStartBtn.disabled = false;
    confirmStartBtn.textContent = "Start Session";
  }
});

// Boot
loadRuns();
