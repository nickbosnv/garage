"""Φάκελος δεδομένων (GARAGE_DATA) και .env."""
import os
from pathlib import Path


def data_dir() -> Path:
    value = os.environ.get("GARAGE_DATA")
    if not value:
        raise RuntimeError("Λείπει η μεταβλητή GARAGE_DATA")
    return Path(value)


def load_env(data: Path) -> dict[str, str]:
    path, out = data / ".env", {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            key, sep, value = line.strip().partition("=")
            if sep and not key.startswith("#"):
                out[key.strip()] = value.strip().strip("\"'")
    return out
