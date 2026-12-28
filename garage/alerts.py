"""Ειδοποιήσεις: 30/7/1 ημέρες πριν, 1000/500 χλμ πριν, και μία όταν περάσει. Κάθε μία στέλνεται μία φορά ανά λήξη."""
from datetime import date

from . import catalog, tasks
from .fmt import gr_date, km as show_km


def _steps(task: dict, kind: str) -> list[tuple[str, int, str]]:
    """[(λήξη, βήμα, κείμενο)] που ισχύουν τώρα. Μικρότερο βήμα = πιο επείγον, 0 = πέρασε."""
    out, days, left = [], task["days"], task["km_left"]
    if days is not None and days <= max(catalog.DAYS_BEFORE):
        step = 0 if days < 0 else min(d for d in catalog.DAYS_BEFORE if days <= d)
        when = gr_date(task["next_date"])
        text = {0: f"λήγει σήμερα, {when}", 1: f"αύριο, {when}"}.get(days, f"σε {days} ημέρες, {when}")
        out.append((task["next_date"], step, f"έληξε στις {when}" if days < 0 else text))
    if left is not None and left <= catalog.KM_BEFORE[kind]:
        text = f"σε {show_km(left)} χλμ (στα {show_km(task['next_km'])})" if left > 0 else f"πέρασε τα {show_km(task['next_km'])} χλμ"
        out.append((f"km:{task['next_km']}", 1 if left > 0 else 0, text))
    return out


def pending(conn, today: date | None = None) -> tuple[list[str], list[tuple]]:
    """(γραμμές μηνύματος, τι να σημειωθεί ως σταλμένο αφού φύγει το μήνυμα)."""
    lines, marks = [], []
    for vehicle in conn.execute("SELECT * FROM vehicles WHERE archived=0 ORDER BY kind, id").fetchall():
        found = []
        for task in tasks.listing(conn, vehicle, today):
            new = [s for s in _steps(task, vehicle["kind"]) if not conn.execute(
                "SELECT 1 FROM alerts WHERE task_id=? AND due=? AND step<=?", (task["id"], s[0], s[1])).fetchone()]
            if new:
                guess = "" if task["confirmed"] else " (πρόταση, έλεγξέ την)"
                found.append(f"- {task['label']}: {' και '.join(s[2] for s in new)}{guess}")
                marks += [(task["id"], s[0], s[1]) for s in new]
        if found:
            lines += [f"**{vehicle['name']}**", *found, ""]
    return lines, marks


def run(conn, send, today: date | None = None) -> int:
    """Στέλνει ένα μήνυμα με ό,τι νέο υπάρχει. Αν η αποστολή αποτύχει, δεν σημειώνεται τίποτα."""
    lines, marks = pending(conn, today)
    if marks:
        send("\n".join(lines).strip())
        conn.executemany("INSERT OR IGNORE INTO alerts (task_id, due, step) VALUES (?,?,?)", marks)
        conn.commit()
    return len(marks)
