"""Νυχτερινό αντίγραφο της βάσης κατευθείαν στον Seagate (python -m garage.backup). Κρατά 60 ημέρες και 1η κάθε μήνα."""
import os
import shutil
import sqlite3
from datetime import date, datetime
from pathlib import Path

from .config import data_dir

MOUNT = "/mnt/backup2"
DEST = "/mnt/backup2/pi-backup/garage"


def run(data: Path, dest: Path, mount: str | None = MOUNT, today: date | None = None) -> Path:
    if mount and not os.path.ismount(mount):
        raise RuntimeError(f"Ο δίσκος {mount} δεν είναι συνδεδεμένος: το αντίγραφο ΔΕΝ έγινε")
    dest.mkdir(parents=True, exist_ok=True)
    out = dest / f"garage-{today or date.today()}.db"
    tmp = out.with_suffix(".tmp")
    tmp.unlink(missing_ok=True)
    source, target = sqlite3.connect(data / "garage.db"), sqlite3.connect(tmp)
    try:
        source.backup(target)
        target.execute("PRAGMA journal_mode=DELETE")
        result = target.execute("PRAGMA integrity_check").fetchone()[0]
    finally:
        target.close()
        source.close()
    if result != "ok":
        raise RuntimeError(f"Το αντίγραφο απέτυχε στον έλεγχο: {result}")
    tmp.replace(out)
    for old in sorted(p for p in dest.glob("garage-*.db") if not p.stem.endswith("-01"))[:-60]:
        old.unlink()
    photos = dest / "photos"  # μόνο οι νέες· στο αντίγραφο δεν σβήνεται ποτέ φωτογραφία
    photos.mkdir(exist_ok=True)
    for src in (data / "photos").glob("*.jpg"):
        if not (photos / src.name).exists():
            part = shutil.copyfile(src, photos / (src.name + ".tmp"))
            part.replace(photos / src.name)
    (data / "last-backup").write_text(datetime.now().isoformat(timespec="seconds"))
    return out


def age_days(data: Path) -> int | None:
    """Ημέρες από το τελευταίο πετυχημένο αντίγραφο (None = κανένα ακόμα)."""
    try:
        return (datetime.now() - datetime.fromisoformat((data / "last-backup").read_text().strip())).days
    except (OSError, ValueError):
        return None


if __name__ == "__main__":
    print("backup ok:", run(data_dir(), Path(DEST)))
