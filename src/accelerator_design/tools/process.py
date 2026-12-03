"""Credential-free subprocesses with process-group timeouts and bounded logs."""
from __future__ import annotations

import math
import os
import selectors
import signal
import subprocess
import time
from pathlib import Path


class ToolError(RuntimeError):
    def __init__(self, status, detail):
        super().__init__(detail)
        self.status = status


class ToolRunner:
    def __init__(self, seconds=3600, max_calls=200):
        self.deadline = time.monotonic() + seconds
        self.max_calls = max_calls
        self.calls = 0

    def run(self, command, cwd, timeout, label, *, max_log_bytes=16*1024*1024,
            max_artifact_bytes=128*1024*1024):
        if any(type(value) is not int or value < 1
               for value in (max_log_bytes, max_artifact_bytes)):
            raise ValueError("Output limits must be positive byte counts")
        if self.calls >= self.max_calls:
            raise ToolError("tool_budget", "Tool call budget exhausted")
        started = time.monotonic()
        remaining = self.deadline - started
        if remaining <= 0:
            raise ToolError("wall_timeout", "Run wall time exhausted")
        # Charge process setup to both budgets, and retain which deadline wins.
        # A global timeout cannot be repaired by proposing different hardware.
        wall_limited = remaining <= timeout
        deadline = min(self.deadline, started + timeout)
        timeout = deadline - started
        self.calls += 1
        cwd = Path(cwd).resolve()
        env = {k: os.environ[k] for k in ("PATH", "SYSTEMROOT") if k in os.environ}
        env.update({"HOME": str(cwd), "TMPDIR": str(cwd), "LC_ALL": "C"})
        log = cwd / (label + ".log")

        def limits():
            import resource
            resource.setrlimit(resource.RLIMIT_FSIZE, (max_artifact_bytes, max_artifact_bytes))
            cpu = max(1, math.ceil(timeout)+1)
            resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu))

        def stop(child):
            if os.name == "posix":
                try:
                    os.killpg(child.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            elif child.poll() is None:
                child.kill()
            child.wait()

        try:
            with log.open("wb") as output:
                child = subprocess.Popen(command, cwd=cwd, env=env,
                                         stdin=subprocess.DEVNULL,
                                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                         start_new_session=True,
                                         preexec_fn=limits if os.name == "posix" else None)
                written = 0
                try:
                    # Drain output while waiting: logs have an independent bound,
                    # while RLIMIT_FSIZE applies to files written by the tool.
                    with selectors.DefaultSelector() as selector:
                        selector.register(child.stdout, selectors.EVENT_READ)
                        while selector.get_map() or child.poll() is None:
                            remaining = deadline - time.monotonic()
                            if remaining <= 0:
                                if wall_limited:
                                    raise ToolError("wall_timeout", f"Run wall time exhausted during {label}")
                                raise ToolError("tool_timeout", f"{label} exceeded {timeout:.2f}s")
                            for key, _ in selector.select(min(remaining, 0.1)):
                                chunk = os.read(key.fileobj.fileno(), 65536)
                                if not chunk:
                                    selector.unregister(key.fileobj)
                                    continue
                                available = max_log_bytes - written
                                output.write(chunk[:available])
                                written += min(len(chunk), available)
                                if len(chunk) > available:
                                    raise ToolError("log_limit", f"{label} exceeded {max_log_bytes} log bytes")
                        child.wait()
                except BaseException:
                    stop(child)
                    raise
                finally:
                    child.stdout.close()
            with log.open("rb") as output:
                output.seek(max(0, log.stat().st_size - 65536))
                text = output.read().decode(errors="replace")
            if child.returncode:
                # Some tools handle EFBIG and exit normally with a failure code
                # instead of being terminated directly by SIGXFSZ.
                size_limited = (os.name == "posix" and child.returncode == -signal.SIGXFSZ)
                size_limited = size_limited or any(
                    path != log and path.is_file() and path.stat().st_size >= max_artifact_bytes
                    for path in cwd.rglob("*"))
                if size_limited:
                    raise ToolError("artifact_limit", f"{label} reached the {max_artifact_bytes}-byte file limit")
                raise ToolError(label + "_failed", text[-8000:])
            return text
        except OSError as error:
            raise ToolError("infrastructure_error", str(error)) from error
