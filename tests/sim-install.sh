#!/bin/bash
# Puts AFC and this module in an emulated M1D's files (never a printer's).
# usage: sim-install.sh ROOT AFC_DIR HERE     ROOT = .../root/home/sovol
set -euo pipefail
H=$1 AFC=$2 HERE=$3 C=$1/printer_data/config
ls -d "$H/klipper/klippy/extras" >/dev/null
for f in "$AFC"/extras/AFC*.py; do cp "$f" "$H/klipper/klippy/extras/"; done
cp "$HERE/extras/m1d_afc.py" "$H/klipper/klippy/extras/"
mkdir -p "$C/AFC"
cp "$HERE"/config/AFC/*.cfg "$C/AFC/"
[ -f "$C/AFC/AFC.var.unit" ] || echo '{}' > "$C/AFC/AFC.var.unit"
grep -q 'AFC/M1D_AFC.cfg' "$C/printer.cfg" || sed -i '0,/^\[include user_config.cfg\]/s//&\n[include AFC\/M1D_AFC.cfg]/' "$C/printer.cfg"
