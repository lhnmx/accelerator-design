"""Fixed simulation/synthesis pipeline. Missing measurements never become zero."""
from __future__ import annotations

import collections
import json
import re
import shutil
import uuid
from dataclasses import asdict, dataclass
from pathlib import Path

from ..core.records import digest, write_json
from .process import ToolError, ToolRunner
from .reference import suite, testbench, validate_cases


@dataclass(frozen=True)
class EvaluationConfig:
    length: int = 16
    seed: int = 2026
    random_cases: int = 100
    cycle_limit: int = 256
    tool_timeout: float = 60
    synthesis_timeout: float = 300
    max_log_bytes: int = 16*1024*1024
    max_artifact_bytes: int = 128*1024*1024
    synthesis_flow: str = "bounded"
    iverilog: str = "iverilog"
    vvp: str = "vvp"
    yosys: str = "yosys"

    def __post_init__(self):
        if self.length not in (16, 32, 64):
            raise ValueError("Unsupported length")
        if not 1 <= self.random_cases <= 10000 or not 1 <= self.cycle_limit <= 10000:
            raise ValueError("Invalid test bounds")
        if not 0 < self.tool_timeout <= 3600 or not 0 < self.synthesis_timeout <= 3600:
            raise ValueError("Invalid tool timeout")
        if any(type(value) is not int or not 1 <= value <= 1024*1024*1024
               for value in (self.max_log_bytes, self.max_artifact_bytes)):
            raise ValueError("Output limits must be positive byte counts, at most 1 GiB")
        if self.synthesis_flow not in ("bounded", "standard"):
            raise ValueError("Unknown synthesis flow")


def validate_source(source):
    """Conservative policy for trusted local RTL; not an arbitrary-code sandbox.

    Optimization agents never submit source. They select a trusted template.
    This additional check rejects common simulation/synthesis escape mechanisms.
    """
    if len(source.encode()) > 128000:
        raise ValueError("Source exceeds 128KB")
    if re.search(r"verilator|synopsys|synthesis\s+(translate|keep)|translate_off", source, re.I):
        raise ValueError("Tool-specific directives are forbidden")
    clean = re.sub(r"/\*.*?\*/|//[^\n]*", "", source, flags=re.S)
    clean = re.sub(r"^\s*`timescale\s+\d+\s*[munpf]?s\s*/\s*\d+\s*[munpf]?s\s*$",
                   "", clean, flags=re.M)
    if "`" in clean or '"' in clean or "(*" in clean:
        raise ValueError("Preprocessor directives, strings and attributes are forbidden")
    if re.search(r"\b(initial|final|force|release|fork|join|specify|primitive|real|realtime)\b", clean):
        raise ValueError("Simulation-only constructs are forbidden")
    if re.search(r"\$(?!signed\b|unsigned\b|clog2\b)\w+", clean):
        raise ValueError("System tasks/functions are forbidden")
    if re.findall(r"\bmodule\s+(\w+)", clean) != ["dot_product"]:
        raise ValueError("Exactly one dot_product module is required")
    if re.search(r"\bnegedge\b", clean) or any(
            clock != "clk" for clock in re.findall(r"\bposedge\s+(\w+)", clean)):
        raise ValueError("Only the rising clk edge is supported")
    if re.search(r"#\s*\d", clean):
        raise ValueError("Delay controls are forbidden")


def resource_counts(netlist):
    modules = netlist.get("modules", {})
    if set(modules) != {"dot_product"}:
        raise ValueError("Netlist must be flattened with one top module")
    top = modules["dot_product"]
    if any(int(str(top.get("attributes", {}).get(key, "0")), 2)
           for key in ("blackbox", "whitebox")):
        raise ValueError("Black-box netlist")
    counts = collections.Counter(cell["type"] for cell in top.get("cells", {}).values())
    if not counts:
        raise ValueError("Empty synthesized circuit")
    gates = r"\$_(BUF|NOT|AND|NAND|OR|NOR|XOR|XNOR|ANDNOT|ORNOT|MUX|NMUX|AOI3|OAI3|AOI4|OAI4)_"
    flops = r"\$_(DFF_[NP]|DFFE_[NP][NP]|SDFF_[NP][NP][01]|SDFFE_[NP][NP][01][NP]|SDFFCE_[NP][NP][01][NP])_"
    for kind in counts:
        if not re.fullmatch(gates + "|" + flops, kind):
            raise ValueError("Unmapped, unsupported or latch cell: " + kind)
    return dict(sorted(counts.items()))


def evaluation_fingerprint(settings, versions):
    """Fingerprint current evaluator code using frozen settings and tool versions.

    This does not execute tools. Continuations still verify live versions and
    measurements before starting any agent calls.
    """
    files = ("evaluator.py", "reference.py", "process.py")
    implementation = {f: digest(Path(__file__).with_name(f).read_text()) for f in files}
    return digest({"settings": settings, "tools": versions, "implementation": implementation})


class Evaluator:
    def __init__(self, root, config=None, runner=None):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.config = config or EvaluationConfig()
        self.runner = runner or ToolRunner()
        self.versions = {}
        self.executables = {}
        self.config_hash = None

    def run_tool(self, command, cwd, timeout, label):
        return self.runner.run(command, cwd, timeout, label,
                               max_log_bytes=self.config.max_log_bytes,
                               max_artifact_bytes=self.config.max_artifact_bytes)

    def initialize(self):
        if self.config_hash:
            return
        for name in ("iverilog", "vvp", "yosys"):
            executable = shutil.which(getattr(self.config, name))
            if not executable:
                raise ToolError("infrastructure_error", f"Missing executable: {getattr(self.config, name)}")
            self.executables[name] = str(Path(executable).resolve())
            flag = "-V"
            output = self.run_tool([executable, flag], self.root, self.config.tool_timeout,
                                     "version_" + name)
            self.versions[name] = output.strip()[:4000]
        self.config_hash = evaluation_fingerprint(asdict(self.config), self.versions)

    def evaluate(self, source, supplemental=None, synthesize=True):
        source_hash = digest(source)
        supplemental = [] if supplemental is None else supplemental
        job = self.root / (source_hash[:12] + "-" + uuid.uuid4().hex[:8])
        job.mkdir()
        result = {"status": "pending", "candidate_hash": source_hash, "config_hash": None,
                  "evaluation_settings": asdict(self.config),
                  "supplemental_hash": None, "latency": None, "interval": None,
                  "resources": None, "logic_depth": None, "effective_delay": None,
                  "cell_types": {}, "artifacts": str(job),
                  "length": self.config.length}
        try:
            validate_source(source)
            validate_cases(supplemental, self.config.length)
            self.initialize()
            result.update(config_hash=self.config_hash, tool_versions=self.versions,
                          supplemental_hash=digest(supplemental))
            cases = suite(self.config.length, self.config.seed, self.config.random_cases) + supplemental
            harness = testbench(self.config.length, cases, self.config.cycle_limit)
            result["suite_hash"] = digest(harness)
            (job / "candidate.sv").write_text(source)
            (job / "tb.sv").write_text(harness)
            compile_log = self.run_tool(
                [self.executables["iverilog"], "-g2012", "-Wall", "-s", "tb", "-o",
                 "simulation.vvp", "candidate.sv", "tb.sv"],
                job, self.config.tool_timeout, "compile")
            if re.search(r"warning:", compile_log, re.I):
                raise ToolError("lint_failed", compile_log[-8000:])
            simulation = self.run_tool([self.executables["vvp"], "simulation.vvp"], job,
                                         self.config.tool_timeout, "simulate")
            matches = re.findall(r"^EVAL_PASS latency=(\d+) interval=(\d+) cases=(\d+)$",
                                 simulation, re.M)
            if len(matches) != 1:
                raise ToolError("simulate_failed", "Missing or ambiguous harness result")
            latency, interval, count = map(int, matches[0])
            if not 1 <= latency <= self.config.cycle_limit or interval != latency+1 or count != len(cases)+2:
                raise ToolError("simulate_failed", "Invalid harness measurement")
            result.update(latency=latency, interval=interval, arithmetic_cases=count)
            if synthesize:
                # Avoid the version-dependent default ABC SAT sweeping script.
                # All methods use the same explicit generic gate mapping flow.
                mapping = ("synth -top dot_product -flatten -noabc\n"
                           'abc -script "+strash;dretime;map"\nopt -fast\n'
                           if self.config.synthesis_flow == "bounded" else
                           "synth -top dot_product -flatten\n")
                flow = (f"read_verilog -sv candidate.sv\n"
                        f"hierarchy -check -top dot_product -chparam N {self.config.length}\n"
                        + mapping + "check -assert\nwrite_json netlist.json\nltp -noff\n")
                (job / "synthesis.ys").write_text(flow)
                synth_log = self.run_tool([self.executables["yosys"], "-s", "synthesis.ys"],
                                          job, self.config.synthesis_timeout, "synthesize")
                counts = resource_counts(json.loads((job / "netlist.json").read_text()))
                ltp_match = re.search(r"Longest topological path in dot_product \(length=(\d+)\):", synth_log)
                logic_depth = int(ltp_match.group(1)) if ltp_match else None
                effective_delay = (latency * logic_depth) if logic_depth is not None else None
                result.update(resources=sum(counts.values()), logic_depth=logic_depth,
                              effective_delay=effective_delay, cell_types=counts,
                              synthesis_flow_hash=digest(flow))
            result["status"] = "pass"
        except ToolError as error:
            result.update(status=error.status, error=str(error)[-8000:])
        except (ValueError, OSError, KeyError, TypeError) as error:
            result.update(status="invalid_candidate_or_artifact", error=str(error)[-8000:])
        write_json(job / "result.json", result)
        return result
