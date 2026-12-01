"""Canonical identities and atomic, controller-owned records."""
from __future__ import annotations
import hashlib
import json
import os
import tempfile
from pathlib import Path

def digest(value):
    raw = value.encode() if isinstance(value, str) else json.dumps(
        value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    return hashlib.sha256(raw).hexdigest()

def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(value, sort_keys=True, indent=2, allow_nan=False) + "\n")
    os.replace(temporary, path)

def write_json_exclusive(path, value):
    """Publish complete JSON atomically, refusing to replace an existing claim."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = json.dumps(value, sort_keys=True, indent=2, allow_nan=False) + "\n"
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, prefix=path.name + ".", suffix=".tmp") as stream:
        stream.write(raw)
        stream.flush()
        os.link(stream.name, path)

class CandidateStore:
    def __init__(self, root):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def create(self, source):
        identity = digest(source)
        path = self.root / (identity + ".sv")
        if path.exists():
            if path.read_text() != source:
                raise ValueError("Candidate store integrity failure")
        else:
            with path.open("x") as stream:
                stream.write(source)
            path.chmod(0o444)
        return identity

    def read(self, identity):
        if len(identity) != 64 or any(c not in "0123456789abcdef" for c in identity):
            raise ValueError("Invalid candidate identity")
        source = (self.root / (identity + ".sv")).read_text()
        if digest(source) != identity:
            raise ValueError("Candidate source hash mismatch")
        return source
