"""Credential-free subprocesses with process-group timeouts and bounded logs."""
from __future__ import annotations

import math
import os
import signal
import subprocess
import time
from pathlib import Path


class ToolError(RuntimeError):
    def __init__(self, status, detail):
        super().__init__(detail)
        self.status = status


class ToolRunner:
    def __init__(self, seconds=600, max_calls=200):
        self.deadline = time.monotonic() + seconds
        self.max_calls = max_calls
        self.calls = 0

    def run(self, command, cwd, timeout, label):
        if self.calls >= self.max_calls:
            raise ToolError("tool_budget", "Tool call budget exhausted")
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            raise ToolError("wall_timeout", "Run wall time exhausted")
        timeout = min(timeout, remaining)
        self.calls += 1
        cwd = Path(cwd).resolve()
        env = {k: os.environ[k] for k in ("PATH", "SYSTEMROOT") if k in os.environ}
        env.update({"HOME": str(cwd), "TMPDIR": str(cwd), "LC_ALL": "C"})
        log = cwd / (label + ".log")

        def limits():
            import resource
            resource.setrlimit(resource.RLIMIT_FSIZE, (16*1024*1024, 16*1024*1024))
            cpu = max(1, math.ceil(timeout)+1)
            resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu))

        try:
            with log.open("wb") as output:
                child = subprocess.Popen(command, cwd=cwd, env=env,
                                         stdin=subprocess.DEVNULL,
                                         stdout=output, stderr=subprocess.STDOUT,
                                         start_new_session=True,
                                         preexec_fn=limits if os.name == "posix" else None)
                try:
                    child.wait(timeout=timeout)
                except subprocess.TimeoutExpired:
                    if os.name == "posix":
                        os.killpg(child.pid, signal.SIGKILL)
                    else:
                        child.kill()
                    child.wait()
                    raise ToolError("tool_timeout", f"{label} exceeded {timeout:.2f}s")
            text = log.read_bytes()[-65536:].decode(errors="replace")
            if child.returncode:
                raise ToolError(label + "_failed", text[-8000:])
            return text
        except OSError as error:
            raise ToolError("infrastructure_error", str(error)) from error
