"""Dashboard HTTP server for monitoring accelerator design runs.

Runs a lightweight local web server with no third-party dependencies.
Monitors build/**/run.json and serves a real-time reactive dashboard.
"""
from __future__ import annotations

import argparse
import http.server
import json
import math
import os
from pathlib import Path
import socket
import socketserver
import subprocess
import sys
import threading
import urllib.parse
import uuid
import webbrowser

STATIC_DIR = Path(__file__).resolve().parent / "static"
REPO_ROOT = Path(__file__).resolve().parent.parent
PUBLISHED_DIR = REPO_ROOT / 'docs' / 'experiments'
sys.path.insert(0, str(REPO_ROOT / "src"))
from accelerator_design.core.records import CandidateStore, write_json
from accelerator_design.core.sessions import load_previous, revised_limits, continuation_attempt_limit
from accelerator_design.core.controller import RunConfig, now
from accelerator_design.core.control import (
    control_lock, requested_control, dashboard_state_lock, acquire_dashboard_worker)
from accelerator_design.core.llm import read_usage_journal
from accelerator_design.experiments import summarize

ACTIVE_LOCK = threading.Lock()

ACTIVE_STATUS = {
    "running": False,
    "status": "idle",
    "error": None,
    "run_id": None,
    "cmd": None,
}


def load_dotenv(env_path: Path):
    if not env_path.exists():
        return
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            k = k.strip()
            v = v.strip().strip('"').strip("'")
            if k not in os.environ:
                os.environ[k] = v


load_dotenv(REPO_ROOT / ".env")


def find_runs(build_dir: Path) -> list[dict]:
    """Scan build directory for run.json files and extract high-level summaries."""
    runs = []
    if not build_dir.exists():
        return runs

    for run_file in build_dir.glob("**/run.json"):
        try:
            mtime = run_file.stat().st_mtime
            data = get_run_details(run_file)
            if not data or 'error' in data:
                continue

            config = data.get("config", {})
            selected = data.get("selected") or {}
            baseline = data.get("baseline") or {}
            attempts = data.get("attempts", [])
            usage = data.get("usage", {})

            runs.append({
                "run_id": data.get("run_id", run_file.parent.name),
                "record_id": run_file.parent.relative_to(build_dir).as_posix(),
                "path": str(run_file),
                "mtime": mtime,
                "team": config.get("team", run_file.parent.parent.name),
                "method": config.get("method", "unknown"),
                "length": config.get("length", 16),
                "status": data.get("status", "unknown"),
                "termination_reason": data.get("termination_reason"),
                "attempts_count": len(attempts),
                "candidate_limit": config.get("candidate_limit", 0),
                "started_at": data.get("started_at"),
                "frozen_at": data.get("frozen_at"),
                "best_latency": selected.get("latency"),
                "baseline_latency": baseline.get("latency"),
                "best_resources": selected.get("resources"),
                "resource_cap": data.get("resource_cap"),
                "accounted_tokens": usage.get("accounted_tokens", 0),
                "estimated_cost_usd": usage.get("estimated_cost_usd", 0.0),
            })
        except Exception:
            continue

    runs.sort(key=lambda r: r["mtime"], reverse=True)
    return runs


def matching_runs(runs, identity):
    """Prefer a path-scoped identity; old unambiguous run IDs remain supported."""
    exact = [r for r in runs if r.get('record_id') == identity]
    return exact or [r for r in runs if r['run_id'] == identity]


def find_comparisons(build_dir):
    """List frozen experiments without running evaluation or trusting their metrics."""
    root = Path(build_dir).resolve()
    comparisons = []
    for path in root.glob('**/selection_manifest.json'):
        try:
            path.resolve().relative_to(root)
            comparisons.append({'comparison_id': path.parent.relative_to(root).as_posix(),
                                'path': str(path), 'mtime': path.stat().st_mtime,
                                'heldout_available': (path.parent/'heldout.json').is_file()})
        except (ValueError, OSError):
            continue
    return sorted(comparisons, key=lambda item: item['mtime'], reverse=True)


def published_comparisons():
    """Committed summaries are available without the ignored raw build artifacts."""
    root = PUBLISHED_DIR.resolve()
    return {p.stem: p for p in sorted(root.glob('*.json'), reverse=True)
            if p.is_file() and p.resolve().parent == root}


def published_summary(path):
    """Adapt the portable report format; never claim a fresh raw-evidence audit."""
    data = json.loads(path.read_text())
    if data['schema'] != 1:
        raise ValueError('Unsupported published report schema')
    groups = data.get('goals', [data])
    rows = [dict(row, constraints={key: group.get('settings', {}).get(key)
                                  for key in ('alpha', 'target_latency', 'target_area')})
            for group in groups for row in group['rows']]
    statuses = {}
    for row in rows:
        for status, count in row['run_statuses'].items():
            statuses[status] = statuses.get(status, 0) + count
    identities = [group['reported_model_identity'] for group in groups]
    ids = sorted({name for identity in identities for name in identity['reported_model_ids']})
    active_identities = [i for i in identities if i['status'] != 'not_applicable']
    identity_status = ('not_applicable' if not active_identities else
                       'verified' if len(ids) == 1 and all(i['status'] == 'verified' for i in active_identities)
                       else 'mixed' if len(ids) > 1 else 'unavailable')
    return {'evidence_source': 'published_summary', 'source_commit': data['source_commit'],
            'rows': rows, 'complete_heldout': None,
            'reported_model_identity': {'status': identity_status, 'reported_model_ids': ids},
            'totals': {'scheduled': sum(r['scheduled'] for r in rows),
                       'heldout_valid': sum(r['heldout_valid'] for r in rows),
                       'run_statuses': statuses, 'accounted_tokens': data['totals']['tokens'],
                       'estimated_cost_usd': data['totals']['estimated_cost_usd'],
                       'requests': data['totals']['requests']},
            'interpretation': 'Published results from commit ' + data['source_commit'] +
                             '. These descriptive comparisons do not establish general superiority. '
                             'Generic cells and logic-depth scores are not physical area or timing.'}


def record_worker_exit(run_path, returncode):
    """Record observed process exit separately from immutable run checkpoints."""
    if run_path.exists():
        write_json(run_path.parent/'worker-exit.json', {
            'schema': 1, 'run_id': run_path.parent.name,
            'returncode': returncode, 'observed_at': now()})


def runtime_record(build_dir):
    path = build_dir / '.dashboard-active.json'
    if not path.exists():
        return None
    record = json.loads(path.read_text())
    if not isinstance(record, dict) or record.get('schema') != 1:
        raise ValueError('Invalid dashboard runtime record')
    relative = Path(record['record_id'])
    root = (build_dir / relative).resolve()
    if (relative.is_absolute() or '..' in relative.parts or root == build_dir.resolve()
            or not root.is_relative_to(build_dir.resolve()) or root.name != record['run_id']):
        raise ValueError('Invalid dashboard worker path')
    return dict(record, run_path=str(root / 'run.json'))


def finish_orphaned_record(record):
    """A released inherited lease proves the owner is gone, without a PID guess."""
    if record is None:
        return
    path = Path(record['run_path'])
    data = get_run_details(path) or {}
    if path.exists() and not data.get('frozen_at') and not (path.parent/'worker-exit.json').exists():
        record_worker_exit(path, None)


def refresh_active_status(build_dir):
    """Caller holds ACTIVE_LOCK; preserve legacy in-memory state without metadata."""
    with dashboard_state_lock(build_dir):
        lease = acquire_dashboard_worker(build_dir)
        try:
            record = runtime_record(build_dir)
            if record is None:
                if lease is None:
                    ACTIVE_STATUS.update(running=True, status='running', error=None,
                                         run_id=None, record_id=None, run_path=None)
                return
            if lease is not None:
                finish_orphaned_record(record)
            data = get_run_details(Path(record['run_path'])) or {}
            running = lease is None
            same_run = ACTIVE_STATUS.get('record_id') == record['record_id']
            error = ACTIVE_STATUS.get('error') if same_run and not running else None
            if not running and not data:
                error = error or 'Worker exited before producing a run record'
            if not running and data.get('status') == 'interrupted':
                error = data.get('termination_reason')
            ACTIVE_STATUS.update(running=running, status='running' if running else data.get('status', 'failed'),
                run_id=record['run_id'], record_id=record['record_id'], run_path=record['run_path'],
                error=error, termination_reason=data.get('termination_reason'),
                pending_control=requested_control(Path(record['run_path']).parent) if running else None)
        finally:
            if lease is not None:
                lease.close()


def get_run_details(run_path: Path) -> dict | None:
    """Read full run.json file."""
    if not run_path.exists():
        return None
    try:
        with open(run_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        # Frozen records are authoritative. In-flight reservations can be newer
        # than the last full checkpoint, including after an abrupt worker exit.
        journal = run_path.parent / 'usage.json'
        if not data.get('frozen_at') and journal.exists():
            try:
                data['usage'] = read_usage_journal(journal, data.get('run_id', run_path.parent.name))
            except (ValueError, OSError, KeyError, TypeError) as error:
                data['usage_journal_error'] = str(error)
        exit_path = run_path.parent/'worker-exit.json'
        if not data.get('frozen_at') and exit_path.exists():
            try:
                exit_record = json.loads(exit_path.read_text())
                if (not isinstance(exit_record, dict) or exit_record.get('schema') != 1
                        or exit_record.get('run_id') != data.get('run_id', run_path.parent.name)
                        or ('returncode' not in exit_record)
                        or (exit_record['returncode'] is not None and type(exit_record['returncode']) is not int)):
                    raise ValueError('Invalid worker exit record')
                data['status'] = 'interrupted'
                code = exit_record['returncode']
                data['termination_reason'] = ('Worker owner exited before finalizing (exit code unavailable)'
                    if code is None else f'Worker exited before finalizing (exit code {code})')
                data['worker_exit'] = exit_record
            except (ValueError, OSError, TypeError) as error:
                data['worker_exit_error'] = str(error)
        return data
    except Exception as e:
        return {"error": str(e)}


def create_handler(build_dir: Path):
    class DashboardHandler(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(STATIC_DIR), **kwargs)

        def log_message(self, format, *args):
            if args and "404" in str(args[0]):
                sys.stderr.write(f"[dashboard] {args[0]} - {args[1]}\n")

        def end_headers(self):
            # Local source files change in place; cached helpers can otherwise
            # disagree with a freshly loaded app.js after an update.
            self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
            super().end_headers()

        def send_json(self, data: object, status: int = 200):
            payload = json.dumps(data, indent=2).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def do_POST(self):
            path = urllib.parse.urlparse(self.path).path.rstrip("/")
            try:
                origin = self.headers.get("Origin")
                if origin and urllib.parse.urlparse(origin).netloc != self.headers.get("Host"):
                    return self.send_json({"error": "Cross-origin run control is not allowed"}, 403)
                size = int(self.headers.get("Content-Length", 0))
                if not 0 <= size <= 65536:
                    raise ValueError("Invalid request size")
                req = json.loads(self.rfile.read(size) or b"{}")
                if not isinstance(req, dict):
                    raise ValueError("Expected a JSON object")
                if path in ("/api/pause", "/api/stop"):
                    with ACTIVE_LOCK:
                        refresh_active_status(build_dir)
                        if not ACTIVE_STATUS.get("running"):
                            return self.send_json({"error": "No active run"}, 409)
                        if not ACTIVE_STATUS.get('run_path'):
                            return self.send_json({'error': 'Initializing; try again in a moment'}, 409)
                        root = Path(ACTIVE_STATUS["run_path"]).parent
                        if not root.exists():
                            return self.send_json({"error": "Initializing; try again in a moment"}, 409)
                        action = path.rsplit("/", 1)[-1]
                        with control_lock(root):
                            latest = get_run_details(root / 'run.json') or {}
                            if latest.get('frozen_at') or latest.get('status') == 'interrupted':
                                return self.send_json({'error': 'Session already finalized',
                                                       'status': latest.get('status')}, 409)
                            if action == 'pause' and requested_control(root) == 'stop':
                                return self.send_json({'error': 'Stop already requested'}, 409)
                            write_json(root / "control.json", {"action": action})
                        ACTIVE_STATUS["pending_control"] = action
                    return self.send_json({"status": action + "_requested"})
                if path not in ("/api/start-run", "/api/continue"):
                    return self.send_json({"error": "Endpoint not found"}, 404)
                with ACTIVE_LOCK:
                    refresh_active_status(build_dir)
                    if ACTIVE_STATUS.get("running"):
                        return self.send_json({"error": "A session is already running"}, 409)
                    run_id = "run-" + uuid.uuid4().hex[:12]
                    if path == "/api/continue":
                        matches = matching_runs(find_runs(build_dir), req.get('run_id'))
                        if len(matches) != 1:
                            raise ValueError("Select one saved session segment")
                        previous = load_previous(matches[0]["path"])
                        team = previous["config"]["team"]
                        additional = int(req.get("candidates", 6))
                        continuation_attempt_limit(previous, additional)
                        if previous['config']['method'] in ('four-agent', 'single-agent') and not os.getenv('OPENAI_API_KEY'):
                            raise ValueError("OPENAI_API_KEY is not configured")
                        arguments = ["--team", team, "--resume", matches[0]["path"],
                                     "--candidates", str(additional)]
                        if req.get("extend_budgets") is True:
                            token_limit = int(req["tokens"])
                            dollar_limit = float(req["dollars"])
                            revised_limits(previous["cli_arguments"], token_limit, dollar_limit)
                            arguments += ["--resume-token-limit", str(token_limit),
                                          "--resume-dollar-limit", str(dollar_limit)]
                    else:
                        team = "live-run"
                        method = req.get("method", "sweep")
                        if method not in ("four-agent", "single-agent", "sweep"):
                            raise ValueError("Invalid method")
                        config = RunConfig(team, method=method, length=int(req.get("length", 16)),
                            candidate_limit=int(req.get("candidates", 6)),
                            goal=req.get("goal", "min-latency"),
                            min_candidates=int(req.get("min_candidates", 3)),
                            patience=int(req.get("patience", 3)),
                            target_latency=int(req["target_latency"]) if req.get("target_latency") else None,
                            target_area=int(req["target_area"]) if req.get("target_area") else None)
                        arguments = ["--team", team, "--method", method, "--length", str(config.length),
                            "--candidates", str(config.candidate_limit), "--goal", config.goal,
                            "--min-candidates", str(config.min_candidates), "--patience", str(config.patience)]
                        prompt = req.get("prompt", "")
                        if not isinstance(prompt, str) or len(prompt) > 4000:
                            raise ValueError("Prompt must be at most 4000 characters")
                        if prompt:
                            arguments += ["--prompt", prompt]
                        for key in ("target_latency", "target_area"):
                            if getattr(config, key):
                                arguments += ["--" + key.replace("_", "-"), str(getattr(config, key))]
                        if method in ("four-agent", "single-agent"):
                            model = req.get("model")
                            if not isinstance(model, str) or not model.strip():
                                raise ValueError("Select a model")
                            if not os.getenv("OPENAI_API_KEY"):
                                raise ValueError("OPENAI_API_KEY is not configured")
                            rates = [float(req.get(k, 0)) for k in ("dollars", "input_rate", "output_rate")]
                            if any(not math.isfinite(x) or x <= 0 for x in rates):
                                raise ValueError("Budget and input/output price estimates must be positive")
                            tokens = int(req.get("tokens", 100000))
                            if not 1 <= tokens <= 1000000:
                                raise ValueError("Invalid token budget")
                            arguments += ["--live", "--provider", "openai", "--model", model,
                                "--dollars-per-run", str(rates[0]), "--input-usd-per-million", str(rates[1]),
                                "--output-usd-per-million", str(rates[2]), "--tokens", str(tokens)]
                    run_path = build_dir / team / run_id / "run.json"
                    record_id = run_path.parent.relative_to(build_dir).as_posix()
                    cmd = [sys.executable, "-m", "accelerator_design", "run", *arguments,
                           "--output", str(build_dir), "--run-id", run_id]
                    with dashboard_state_lock(build_dir):
                        lease = acquire_dashboard_worker(build_dir)
                        if lease is None:
                            return self.send_json({'error': 'A session is already running'}, 409)
                        try:
                            finish_orphaned_record(runtime_record(build_dir))
                            write_json(build_dir/'.dashboard-active.json', {
                                'schema': 1, 'run_id': run_id, 'record_id': record_id, 'launched_at': now()})
                        except BaseException:
                            lease.close()
                            raise
                    ACTIVE_STATUS.update(running=True, status="running", error=None, run_id=run_id,
                                         record_id=record_id, run_path=str(run_path), pending_control=None)
                    def run_proc():
                        try:
                            env = dict(os.environ, PYTHONPATH=str(REPO_ROOT / "src"))
                            proc = subprocess.run(cmd, cwd=REPO_ROOT, env=env,
                                                  stdin=subprocess.DEVNULL, capture_output=True, text=True,
                                                  pass_fds=(lease.fileno(),), start_new_session=True)
                            record_worker_exit(run_path, proc.returncode)
                            data = get_run_details(run_path) or {}
                            with ACTIVE_LOCK:
                                ACTIVE_STATUS.update(running=False,
                                    status=data.get("status", "failed"),
                                    error=(proc.stderr or proc.stdout)[-4000:] if proc.returncode else None,
                                    termination_reason=data.get("termination_reason"), pending_control=None)
                        except Exception as error:
                            with ACTIVE_LOCK:
                                ACTIVE_STATUS.update(running=False, status="failed", error=str(error))
                        finally:
                            lease.close()
                    try:
                        threading.Thread(target=run_proc, daemon=True).start()
                    except BaseException:
                        lease.close()
                        ACTIVE_STATUS.update(running=False, status='failed')
                        raise
                return self.send_json({"status": "started", "run_id": run_id, "record_id": record_id})
            except (ValueError, TypeError, OSError, KeyError) as error:
                return self.send_json({"error": str(error)}, 400)

        def do_GET(self):
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path.rstrip("/")

            if path == "/api/status":
                with ACTIVE_LOCK:
                    try:
                        refresh_active_status(build_dir)
                    except (ValueError, TypeError, KeyError, OSError) as error:
                        return self.send_json({'running': True, 'status': 'failed',
                                               'error': 'Cannot verify active worker: ' + str(error)})
                    status_payload = dict(ACTIVE_STATUS)
                if status_payload.get("run_path"):
                    latest = get_run_details(Path(status_payload["run_path"]))
                    if isinstance(latest, dict):
                        for key in ("phase", "phase_detail", "progress", "termination_reason", "session_id"):
                            status_payload[key] = latest.get(key)
                return self.send_json(status_payload)

            if path == "" or path == "/index.html":
                self.path = "/index.html"
                return super().do_GET()

            if path == "/api/runs":
                runs = find_runs(build_dir)
                return self.send_json({"runs": runs})

            if path == '/api/comparisons':
                return self.send_json({'comparisons': [
                    {key: value for key, value in item.items() if key != 'path'}
                    for item in find_comparisons(build_dir)]})

            if path == '/api/published-comparisons':
                return self.send_json({'comparisons': [
                    {'comparison_id': identity} for identity in published_comparisons()]})

            if path == '/api/published-comparison':
                identity = urllib.parse.parse_qs(parsed.query).get('id', [None])[0]
                target = published_comparisons().get(identity)
                if target is None:
                    return self.send_json({'error': 'Published comparison not found'}, 404)
                try:
                    return self.send_json(dict(published_summary(target), comparison_id=identity))
                except (ValueError, OSError, KeyError, TypeError) as error:
                    return self.send_json({'error': 'Cannot read published comparison: ' + str(error)}, 422)

            if path == '/api/comparison':
                identity = urllib.parse.parse_qs(parsed.query).get('id', [None])[0]
                target = next((item for item in find_comparisons(build_dir)
                               if item['comparison_id'] == identity), None)
                if target is None:
                    return self.send_json({'error': 'Comparison not found'}, 404)
                if not target['heldout_available']:
                    return self.send_json({'error': 'Selections are frozen; held-out outcomes are not available yet'}, 409)
                try:
                    manifest = Path(target['path'])
                    evidence = json.loads(manifest.read_text())
                    for entry in evidence['runs']:
                        Path(entry['run']).resolve().relative_to(Path(build_dir).resolve())
                    report = summarize(manifest, manifest.parent/'heldout.json')
                    return self.send_json(dict(report, comparison_id=identity))
                except (ValueError, OSError, KeyError, TypeError) as error:
                    return self.send_json({'error': 'Cannot verify comparison: ' + str(error)}, 422)

            if path.startswith("/api/runs/"):
                run_id = urllib.parse.unquote(path[len("/api/runs/"):])
                runs = find_runs(build_dir)
                if run_id == "latest":
                    if not runs:
                        return self.send_json({"error": "No runs found"}, status=404)
                    target = runs[0]
                else:
                    matches = matching_runs(runs, run_id)
                    if not matches:
                        return self.send_json({"error": f"Run '{run_id}' not found"}, status=404)
                    if len(matches) != 1:
                        return self.send_json({"error": "Run ID is ambiguous; select its scoped record ID"}, status=409)
                    target = matches[0]

                data = get_run_details(Path(target["path"]))
                if data is None:
                    return self.send_json({"error": "Failed to read run data"}, status=404)
                data['record_id'] = target.get('record_id', data.get('run_id'))
                data['can_continue'] = False
                data['continuation_unavailable_reason'] = None
                if data.get('status') in ('paused', 'completed', 'budget_stopped'):
                    try:
                        load_previous(target['path'])
                        data['can_continue'] = True
                    except (ValueError, OSError, KeyError, TypeError) as error:
                        data['continuation_unavailable_reason'] = str(error)
                try:
                    selected = data.get("selected") or {}
                    data["selected_rtl"] = CandidateStore(Path(target["path"]).parent / "candidates").read(selected["candidate_hash"]) if selected.get("candidate_hash") else None
                except (ValueError, OSError) as error:
                    data["selected_rtl"] = None
                    data["can_continue"] = False
                    data['continuation_unavailable_reason'] = 'Selected RTL unavailable: ' + str(error)
                return self.send_json(data)

            # Serve static assets
            return super().do_GET()

    return DashboardHandler


def find_free_port(start_port: int = 8080, max_tries: int = 20, host: str = "127.0.0.1") -> int:
    for port in range(start_port, start_port + max_tries):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                # Match the real server's address/reuse policy. Recently closed
                # connections must not send an idle dashboard to another port.
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                s.bind((host, port))
                return port
        except OSError:
            continue
    return start_port


def main():
    parser = argparse.ArgumentParser(description="Accelerator Multi-Agent Dashboard")
    parser.add_argument("--port", type=int, default=8080, help="Port to serve on (default: 8080)")
    parser.add_argument("--host", default="127.0.0.1", help="Host to bind to (default: 127.0.0.1)")
    parser.add_argument("--build-dir", type=Path, default=Path("build"), help="Build directory path")
    parser.add_argument("--no-browser", action="store_true", help="Do not automatically open browser")
    args = parser.parse_args()

    build_dir = args.build_dir.resolve()
    port = find_free_port(args.port, host=args.host)

    Handler = create_handler(build_dir)
    socketserver.TCPServer.allow_reuse_address = True
    with socketserver.TCPServer((args.host, port), Handler) as httpd:
        url = f"http://{args.host}:{port}"
        print("=" * 60)
        print("Accelerator Design Agent Dashboard")
        print(f"Serving at: {url}")
        print(f"Monitoring: {build_dir}")
        print("Press Ctrl+C to stop.")
        print("=" * 60)

        if not args.no_browser:
            webbrowser.open(url)

        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print("\nDashboard stopped.")


if __name__ == "__main__":
    main()
