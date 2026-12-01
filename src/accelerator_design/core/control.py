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


@contextmanager
def dashboard_state_lock(build_dir):
    """Serialize launch metadata updates and liveness snapshots across servers."""
    root = Path(build_dir)
    root.mkdir(parents=True, exist_ok=True)
    with (root/'.dashboard-state.lock').open('a') as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(stream, fcntl.LOCK_UN)


def acquire_dashboard_worker(build_dir):
    """Return an exclusive lease, or None when a dashboard worker owns it.

    Pass this descriptor to the child and close it only after the child exits.
    Closing the parent copy on server death leaves the child's lease intact.
    Never explicitly unlock it: flock ownership is shared by inherited copies.
    """
    stream = (Path(build_dir)/'.dashboard-worker.lock').open('a')
    try:
        fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        stream.close()
        return None
    except BaseException:
        stream.close()
        raise
    return stream
