"""Coordinate dashboard requests with finalization in the worker process."""
from contextlib import contextmanager
import fcntl
import json
from pathlib import Path


@contextmanager
def control_lock(root):
    with (Path(root)/'.control.lock').open('a') as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(stream, fcntl.LOCK_UN)


def requested_control(root):
    path = Path(root)/'control.json'
    if path.exists():
        action = json.loads(path.read_text()).get('action')
        if action in ('pause', 'stop'):
            return action
    return None
