#!/usr/bin/env bash
# Μία φορά, ΣΤΟ Pi, σε κανονικό τερματικό. Ξανατρέχει για να προστεθεί δεύτερο άτομο.
set -euo pipefail
cd "$HOME/apps/garage"
systemctl --user stop garage-telegram.service 2>/dev/null || true
GARAGE_DATA="$HOME/apps/garage-data" .venv/bin/python -m garage.bot setup || true
./deploy/install.sh
