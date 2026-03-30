#!/bin/bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
INSTALL_DIR="${INSTALL_DIR:-$SCRIPT_DIR}"
RUN_AS_USER="${RUN_AS_USER:-${SUDO_USER:-$USER}}"
RUN_AS_GROUP="${RUN_AS_GROUP:-$RUN_AS_USER}"
PYTHON_BIN="${PYTHON_BIN:-$INSTALL_DIR/venv/bin/python}"
ENV_FILE="${ENV_FILE:-/etc/gpu-pricing-tracker.env}"
SYSTEMD_DIR="${SYSTEMD_DIR:-/etc/systemd/system}"

render_unit() {
  local src="$1"
  local dest="$2"
  sed \
    -e "s|__INSTALL_DIR__|$INSTALL_DIR|g" \
    -e "s|__RUN_AS_USER__|$RUN_AS_USER|g" \
    -e "s|__RUN_AS_GROUP__|$RUN_AS_GROUP|g" \
    -e "s|__PYTHON_BIN__|$PYTHON_BIN|g" \
    -e "s|__ENV_FILE__|$ENV_FILE|g" \
    "$src" | sudo tee "$SYSTEMD_DIR/$dest" >/dev/null
}

echo "Installing GPU Pricing Tracker systemd units"

render_unit "$SCRIPT_DIR/systemd/price_monitor.service" "price_monitor.service"
render_unit "$SCRIPT_DIR/systemd/price_api.service" "price_api.service"
render_unit "$SCRIPT_DIR/systemd/price_dashboard.service" "price_dashboard.service"

if [ ! -f "$ENV_FILE" ]; then
  sudo cp "$SCRIPT_DIR/.env.example" "$ENV_FILE"
  sudo chmod 600 "$ENV_FILE"
  echo "Created $ENV_FILE from .env.example; fill in real values before starting services."
else
  echo "Keeping existing $ENV_FILE"
fi

sudo systemctl daemon-reload
sudo systemctl enable price_monitor.service
sudo systemctl enable price_api.service
sudo systemctl enable price_dashboard.service

echo "Installed units to $SYSTEMD_DIR"
