"""Dashboard HTTP server for monitoring accelerator design runs.

Runs a lightweight local web server with no third-party dependencies.
Monitors build/**/run.json and serves a real-time reactive dashboard.
"""
from __future__ import annotations

import argparse
import http.server
import json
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

try:
    from .simulator import run_live_simulation
except (ImportError, ValueError):
    try:
        from dashboard.simulator import run_live_simulation
    except ImportError:
        from simulator import run_live_simulation

STATIC_DIR = Path(__file__).resolve().parent / "static"
REPO_ROOT = Path(__file__).resolve().parent.parent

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
            with open(run_file, "r", encoding="utf-8") as f:
                data = json.load(f)

            config = data.get("config", {})
            selected = data.get("selected") or {}
            baseline = data.get("baseline") or {}
            attempts = data.get("attempts", [])
            usage = data.get("usage", {})

            runs.append({
                "run_id": data.get("run_id", run_file.parent.name),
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


def get_run_details(run_path: Path) -> dict | None:
    """Read full run.json file."""
    if not run_path.exists():
        return None
    try:
        with open(run_path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        return {"error": str(e)}


def create_handler(build_dir: Path):
    class DashboardHandler(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(STATIC_DIR), **kwargs)

        def log_message(self, format, *args):
            if args and "404" in str(args[0]):
                sys.stderr.write(f"[dashboard] {args[0]} - {args[1]}\n")

        def send_json(self, data: object, status: int = 200):
            payload = json.dumps(data, indent=2).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
            self.end_headers()
            self.wfile.write(payload)

        def do_POST(self):
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path.rstrip("/")

            if path == "/api/start-run":
                content_len = int(self.headers.get("Content-Length", 0))
                body = self.rfile.read(content_len) if content_len > 0 else b"{}"
                try:
                    req = json.loads(body.decode("utf-8"))
                except Exception:
                    req = {}

                mode = req.get("mode", "demo")
                vec_length = int(req.get("length", 16))
                candidates = int(req.get("candidates", 3))

                if mode == "demo":
                    run_id = run_live_simulation(build_dir, length=vec_length, candidates=candidates)
                    return self.send_json({"status": "started", "run_id": run_id, "mode": "demo"})
                else:
                    # Run real CLI in background subprocess
                    team = req.get("team", "live-run")
                    method = req.get("method", "four-agent")
                    goal = req.get("goal", "min-latency")
                    prompt = req.get("prompt", "")
                    target_latency = req.get("target_latency")

                    cmd = [
                        "uv", "run", "--env-file", ".env", "accelerator-design", "run",
                        "--team", team, "--method", method,
                        "--length", str(vec_length), "--candidates", str(candidates),
                        "--goal", goal
                    ]
                    if prompt:
                        cmd.extend(["--prompt", prompt])
                    if target_latency:
                        cmd.extend(["--target-latency", str(target_latency)])

                    # Automatically attach live parameters if running agent methods
                    if method in ("four-agent", "single-agent") or req.get("live", False):
                        model = req.get("model") or os.getenv("OPENAI_MODEL") or "gpt-4o"
                        cmd.extend([
                            "--live", "--provider", "openai", "--model", model,
                            "--dollars-per-run", "1.0",
                            "--input-usd-per-million", "2.50",
                            "--output-usd-per-million", "10.00",
                            "--tokens", "100000",
                            "--completion-tokens", "2048"
                        ])

                    print(f"[dashboard] Launching run: {' '.join(cmd)}")
                    ACTIVE_STATUS.update({
                        "running": True,
                        "status": "running",
                        "error": None,
                        "run_id": None,
                        "cmd": " ".join(cmd),
                    })

                    def run_proc():
                        try:
                            proc = subprocess.run(cmd, cwd=REPO_ROOT, capture_output=True, text=True)
                            if proc.returncode != 0:
                                sys.stderr.write(f"[dashboard] Run failed (exit {proc.returncode}):\n{proc.stderr}\n")
                                ACTIVE_STATUS.update({
                                    "running": False,
                                    "status": "failed",
                                    "error": proc.stderr or proc.stdout,
                                })
                            else:
                                print(f"[dashboard] Run completed successfully:\n{proc.stdout}")
                                runs = find_runs(build_dir)
                                newest_id = runs[0]["run_id"] if runs else None
                                ACTIVE_STATUS.update({
                                    "running": False,
                                    "status": "completed",
                                    "error": None,
                                    "run_id": newest_id,
                                })
                        except Exception as e:
                            ACTIVE_STATUS.update({
                                "running": False,
                                "status": "failed",
                                "error": str(e),
                            })

                    threading.Thread(target=run_proc, daemon=True).start()
                    return self.send_json({"status": "started", "mode": "real"})

            return self.send_json({"error": "Endpoint not found"}, status=404)

        def do_GET(self):
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path.rstrip("/")

            if path == "/api/status":
                status_payload = dict(ACTIVE_STATUS)
                if ACTIVE_STATUS.get("running"):
                    runs = find_runs(build_dir)
                    if runs:
                        latest = get_run_details(Path(runs[0]["path"]))
                        if isinstance(latest, dict):
                            status_payload["run_id"] = latest.get("run_id") or runs[0]["run_id"]
                            status_payload["phase"] = latest.get("phase")
                            status_payload["phase_detail"] = latest.get("phase_detail")
                return self.send_json(status_payload)

            if path == "" or path == "/index.html":
                self.path = "/index.html"
                return super().do_GET()

            if path == "/api/runs":
                runs = find_runs(build_dir)
                return self.send_json({"runs": runs})

            if path.startswith("/api/runs/"):
                run_id = path[len("/api/runs/"):]
                runs = find_runs(build_dir)
                if run_id == "latest":
                    if not runs:
                        return self.send_json({"error": "No runs found"}, status=404)
                    target = runs[0]
                else:
                    matches = [r for r in runs if r["run_id"] == run_id]
                    if not matches:
                        return self.send_json({"error": f"Run '{run_id}' not found"}, status=404)
                    target = matches[0]

                data = get_run_details(Path(target["path"]))
                if data is None:
                    return self.send_json({"error": "Failed to read run data"}, status=404)
                return self.send_json(data)

            # Serve static assets
            return super().do_GET()

    return DashboardHandler


def find_free_port(start_port: int = 8080, max_tries: int = 20) -> int:
    for port in range(start_port, start_port + max_tries):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.bind(("", port))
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
    port = find_free_port(args.port)

    Handler = create_handler(build_dir)
    socketserver.TCPServer.allow_reuse_address = True
    with socketserver.TCPServer((args.host, port), Handler) as httpd:
        url = f"http://{args.host}:{port}"
        print("=" * 60)
        print("🚀 Accelerator Design Agent Dashboard")
        print(f"📡 Serving at: {url}")
        print(f"📁 Monitoring: {build_dir}")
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
