"""Telegram bot (`python -m garage.bot`): ειδοποιήσεις κάθε πρωί και chat. Μιλά ΜΟΝΟ στα TELEGRAM_CHAT_IDS.
`python -m garage.bot setup`: ζητά το token και βρίσκει ποιοι πάτησαν Start."""
import getpass
import json
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

from . import alerts, ask, db, scan
from .config import data_dir, load_env
from .telegram import Api, TelegramError

HOUR, MAX_LEN = 9, 1000
HELP = ("Σου στέλνω τις υπενθυμίσεις των οχημάτων και απαντώ σε ερωτήσεις, π.χ. «πότε λήγει το ΚΤΕΟ;» ή "
        "«πόσα έδωσα φέτος σε βενζίνη;».\n/new ξεκινά νέα συζήτηση. Οι καταχωρίσεις γίνονται στην εφαρμογή.")


def log(text: str) -> None:
    print(text, file=sys.stderr, flush=True)


def load_state(data: Path) -> dict:
    try:
        return json.loads((data / "telegram-state.json").read_text())
    except (OSError, ValueError):
        return {}


def save_state(data: Path, state: dict) -> None:
    tmp = data / "telegram-state.tmp"
    tmp.write_text(json.dumps(state))
    tmp.replace(data / "telegram-state.json")


def reply(conn, data: Path, api, chat_id: int, question: str) -> None:
    stop = threading.Event()

    def typing():
        while not stop.is_set():
            try:
                api.typing(chat_id)
            except TelegramError:
                pass
            stop.wait(4)

    threading.Thread(target=typing, daemon=True).start()
    try:
        text = ask.answer(conn, data, chat_id, question)
    except scan.ScanError as exc:
        log(f"chat: {exc}")
        text = "Δεν πήρα απάντηση αυτή τη φορά. Δοκίμασε ξανά σε λίγο."
    finally:
        stop.set()
    api.send(chat_id, text)


def handle(conn, data: Path, api, allowed: list[int], update: dict) -> None:
    msg = update.get("message") or {}
    chat_id = (msg.get("chat") or {}).get("id")
    if chat_id not in allowed:
        return
    text = (msg.get("text") or "").strip()
    command = text.split()[0].split("@")[0].lower() if text.startswith("/") else ""
    if command == "/new":
        ask.forget(conn, chat_id)
        api.send(chat_id, "Νέα συζήτηση. Ρώτα.")
    elif command:
        api.send(chat_id, HELP)
    elif text:
        reply(conn, data, api, chat_id, text[:MAX_LEN])
    elif msg.get("photo") or msg.get("document"):
        api.send(chat_id, "Φωτογραφίες και PDF μπαίνουν από την κίτρινη κάμερα της εφαρμογής, για να τα ελέγχεις πριν αποθηκευτούν.")


def morning(conn, data: Path, api, allowed: list[int], state: dict, now: datetime) -> None:
    """Μία φορά τη μέρα, από τις 09:00. Αρκεί να το πάρει ένας για να θεωρηθεί σταλμένο."""
    today = now.date().isoformat()
    if now.hour < HOUR or state.get("alerts") == today:
        return

    def send(text: str) -> None:
        sent = 0
        for chat_id in allowed:
            try:
                api.send(chat_id, text)
                sent += 1
            except TelegramError as exc:
                log(f"ειδοποίηση: {exc}")
        if not sent:
            raise TelegramError("η ειδοποίηση δεν έφυγε σε κανέναν")

    alerts.run(conn, send, now.date())
    state["alerts"] = today
    save_state(data, state)


def cycle(conn, data: Path, api, allowed: list[int], state: dict) -> None:
    morning(conn, data, api, allowed, state, datetime.now())
    for update in api.updates(state.get("offset")):
        state["offset"] = update["update_id"] + 1  # πριν την απάντηση: σε crash δεν ξαναρωτά
        save_state(data, state)
        handle(conn, data, api, allowed, update)


def chat_ids(env: dict) -> list[int]:
    return [int(x) for x in env.get("TELEGRAM_CHAT_IDS", "").split() if x.lstrip("-").isdigit()]


def write_env(data: Path, values: dict[str, str]) -> None:
    path = data / ".env"
    old = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    keep = [line for line in old if line.partition("=")[0].strip() not in values]
    tmp = data / ".env.tmp"
    tmp.touch(mode=0o600)
    tmp.write_text("\n".join([*keep, *(f"{k}={v}" for k, v in values.items())]) + "\n", encoding="utf-8")
    tmp.replace(path)


def setup(data: Path) -> int:
    """Διαδραστικό, στο Pi. Ξανατρέχει για να προστεθεί δεύτερο άτομο."""
    env = load_env(data)
    token = env.get("TELEGRAM_TOKEN") or getpass.getpass("Επικόλλησε το token του BotFather (δεν φαίνεται) και πάτα Enter: ").strip()
    api, ids = Api(token), chat_ids(env)
    try:
        name = api.call("getMe", {})["username"]
    except TelegramError as exc:
        print(f"Το token δεν δουλεύει ({exc}). Ξανατρέξε την εντολή.")
        return 1
    write_env(data, {"TELEGRAM_TOKEN": token})
    input(f"Το bot είναι το @{name}. Ανοίξτε το από κάθε κινητό, πατήστε Start, και μετά Enter εδώ: ")
    seen = {}
    for update in api.updates(None, 0):
        chat = (update.get("message") or {}).get("chat") or {}
        if chat.get("id") and chat["id"] not in ids:
            seen[chat["id"]] = chat.get("first_name") or chat.get("title") or "άγνωστος"
    for chat_id, who in seen.items():
        if input(f"Να έχει πρόσβαση: {who}; (ν/ο) ").strip().lower() in ("ν", "ναι", "y", "yes", "nai"):
            ids.append(chat_id)
    if not ids:
        print("Δεν προστέθηκε κανείς. Πατήστε Start στο bot και ξανατρέξε την εντολή.")
        return 1
    write_env(data, {"TELEGRAM_CHAT_IDS": " ".join(map(str, ids))})
    print(f"Έτοιμο: {len(ids)} άτομα.")
    return 0


def main() -> int:
    data = data_dir()
    if sys.argv[1:] == ["setup"]:
        return setup(data)
    env = load_env(data)
    allowed = chat_ids(env)
    if not env.get("TELEGRAM_TOKEN") or not allowed:
        log("Λείπει TELEGRAM_TOKEN ή TELEGRAM_CHAT_IDS. Τρέξε deploy/telegram-setup.sh")
        return 2
    db.init(data)
    conn, api, state, delay = db.connect(data), Api(env["TELEGRAM_TOKEN"]), load_state(data), 5
    while True:
        try:
            cycle(conn, data, api, allowed, state)
            delay = 5
        except TelegramError as exc:
            log(f"telegram: {exc}, ξανά σε {delay}″")
            time.sleep(delay)
            delay = min(delay * 2, 300)


if __name__ == "__main__":
    sys.exit(main())
