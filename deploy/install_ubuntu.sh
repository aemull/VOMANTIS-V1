#!/usr/bin/env bash
set -euo pipefail

if [ "$(id -u)" -ne 0 ]; then
  echo "Jalankan dengan sudo: sudo bash deploy/install_ubuntu.sh" >&2
  exit 1
fi

if ! grep -qi '^ID=.*ubuntu' /etc/os-release 2>/dev/null; then
  echo "Script ini ditujukan untuk Ubuntu Server." >&2
  exit 1
fi

if ! command -v python3 >/dev/null 2>&1; then
  echo "Memasang python3..."
  apt-get update
  apt-get install -y python3
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec python3 "$SCRIPT_DIR/install_ubuntu.py" "$@"
