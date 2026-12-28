#!/usr/bin/env bash
# Τρέχει ΣΤΟ Pi, από το ~/apps/garage. Ασφαλές να ξανατρέξει.
set -euo pipefail
cd "$HOME/apps/garage"
mkdir -p "$HOME/apps/garage-data" "$HOME/.config/systemd/user" && chmod 700 "$HOME/apps/garage-data"
[ -d .venv ] || python3 -m venv .venv
.venv/bin/pip install -q -r requirements.txt
cp deploy/garage.service deploy/garage-backup.service deploy/garage-backup.timer "$HOME/.config/systemd/user/"
systemctl --user daemon-reload
systemctl --user enable --now garage-backup.timer
systemctl --user enable garage.service
systemctl --user restart garage.service
# Το bot ξεκινά μόνο αν έχει ρυθμιστεί (deploy/telegram-setup.sh)
cp deploy/garage-telegram.service "$HOME/.config/systemd/user/" && systemctl --user daemon-reload
if grep -q '^TELEGRAM_CHAT_IDS=.' "$HOME/apps/garage-data/.env" 2>/dev/null; then
  systemctl --user enable garage-telegram.service && systemctl --user restart garage-telegram.service
fi
