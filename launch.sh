#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
python3 agy_dashboard.py --serve --open
