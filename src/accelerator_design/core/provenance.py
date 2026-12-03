"""Source and runtime identity for matching experiment implementations."""
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
import platform

from .records import digest


def implementation_identity(package_root=None):
    root = Path(package_root) if package_root is not None else Path(__file__).resolve().parents[1]
    runtime = {'python': platform.python_version()}
    for name in ('openai', 'tiktoken'):
        try:
            runtime[name] = version(name)
        except PackageNotFoundError:
            runtime[name] = None
    identity = {'schema': 1, 'runtime': runtime,
                'files': {path.relative_to(root).as_posix(): digest(path.read_text())
                          for path in sorted(root.rglob('*.py')) if '__pycache__' not in path.parts}}
    identity['digest'] = digest(identity)
    return identity


def verify_implementation(identity):
    if not isinstance(identity, dict):
        raise ValueError('Invalid implementation identity')
    unsigned = dict(identity)
    claimed = unsigned.pop('digest', None)
    if (unsigned.get('schema') != 1 or not isinstance(unsigned.get('files'), dict)
            or not unsigned['files'] or not isinstance(unsigned.get('runtime'), dict)
            or digest(unsigned) != claimed):
        raise ValueError('Implementation identity integrity failure')
