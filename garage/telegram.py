"""Ελάχιστος πελάτης Telegram Bot API (μόνο stdlib). Τα σφάλματα δεν περιέχουν ποτέ το token."""
import html
import json
import re
import urllib.error
import urllib.request

POLL, LIMIT = 50, 3800


class TelegramError(RuntimeError):
    pass


class Api:
    def __init__(self, token: str):
        self._url = f"https://api.telegram.org/bot{token}/"

    def call(self, method: str, params: dict, timeout: float = 30):
        req = urllib.request.Request(self._url + method, json.dumps(params).encode(), {"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                out = json.loads(resp.read())
        except urllib.error.HTTPError as exc:
            raise TelegramError(f"{method}: HTTP {exc.code}") from None
        except (OSError, ValueError) as exc:
            raise TelegramError(f"{method}: {type(exc).__name__}") from None
        if not out.get("ok"):
            raise TelegramError(f"{method}: {out.get('error_code')}")
        return out["result"]

    def updates(self, offset: int | None, wait: int = POLL) -> list[dict]:
        return self.call("getUpdates", {"timeout": wait, "offset": offset, "allowed_updates": ["message"]}, wait + 15)

    def send(self, chat_id: int, text: str) -> None:
        for part in split(text):
            self.call("sendMessage", {"chat_id": chat_id, "text": to_html(part), "parse_mode": "HTML"})

    def typing(self, chat_id: int) -> None:
        self.call("sendChatAction", {"chat_id": chat_id, "action": "typing"})


def to_html(text: str) -> str:
    """**έντονα** -> <b>, παύλες -> κουκκίδες, τίτλοι -> έντονα· όλα τα άλλα escaped."""
    lines = []
    for line in html.escape(text, quote=False).splitlines():
        line = re.sub(r"^#+\s+(.*)", lambda m: "**" + m[1].replace("**", "") + "**", line)
        line = re.sub(r"^(\s*)[-*]\s+", r"\1• ", line)
        lines.append(re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", line))
    return "\n".join(lines)


def split(text: str) -> list[str]:
    parts, cur = [], ""
    for line in text.splitlines(keepends=True):
        for piece in (line[i:i + LIMIT] for i in range(0, len(line), LIMIT)):
            if len(cur) + len(piece) > LIMIT:
                parts, cur = [*parts, cur], ""
            cur += piece
    return [p.strip() for p in [*parts, cur] if p.strip()]
