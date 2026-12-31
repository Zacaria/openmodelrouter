#!/bin/sh
# Install or remove the omr.service user unit. Usage: install-user-service.sh install|uninstall
set -eu
here=$(cd "$(dirname "$0")/.." && pwd)
data="$HOME/.local/share/omr"
unit="$HOME/.config/systemd/user/omr.service"
case "${1:-}" in
install)
  mkdir -p "$data" "$(dirname "$unit")"
  install -m 0644 "$here/omr.py" "$data/omr.py"
  # Install the optional exporter without enabling its network calls.
  install -m 0644 "$here/omr_langfuse.py" "$data/omr_langfuse.py"
  install -m 0644 "$here/langfuse-prices.json" "$data/langfuse-prices.json"
  # Keep an operator-edited config; only seed it when absent.
  [ -e "$data/hermes.json" ] || install -m 0600 "$here/examples/hermes.json" "$data/hermes.json"
  install -m 0644 "$here/deploy/omr.service" "$unit"
  systemctl --user daemon-reload
  systemctl --user enable --now omr.service
  ;;
uninstall)
  systemctl --user disable --now omr.service 2>/dev/null || true
  rm -f "$unit"
  systemctl --user daemon-reload
  echo "Kept $data (config and receipts). Delete it manually if no longer needed."
  ;;
*) echo "usage: $0 install|uninstall" >&2; exit 2 ;;
esac
