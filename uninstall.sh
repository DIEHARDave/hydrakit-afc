#!/bin/bash
# Takes hydrakit-afc out: Klipper runs as Sovol made it. Run it as the user Klipper
# runs as (sovol), not root.
#
#   uninstall.sh            your AFC config and AFC's clone stay, so install.sh
#                           brings all back as it was
#   uninstall.sh --purge    also deletes AFC's clone; the config is kept as
#                           AFC.removed-<date>
#
# Environment: as for install.sh.
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
. "${REPO_DIR}/scripts/common.sh"

purge=0
case "${1:-}" in
    "") ;;
    --purge) purge=1 ;;
    -h|--help) sed -n '2,11p' "$0"; exit 0 ;;
    *) die "unknown option $1 (see --help)" ;;
esac
[ "$(id -u)" -ne 0 ] || die "run as the user Klipper runs as (sovol), not root"
[ -f "$PRINTER_CFG" ] || die "${PRINTER_CFG} not found (set PRINTER_DATA)"
check_idle

msg "Removing the include from printer.cfg"
if grep -qxF "$INCLUDE" "$PRINTER_CFG"; then
    # (grep -v fails when nothing is left; a printer.cfg always has more)
    grep -vxF "$INCLUDE" "$PRINTER_CFG" > "${PRINTER_CFG}.new"
    chmod --reference="$PRINTER_CFG" "${PRINTER_CFG}.new"
    mv "${PRINTER_CFG}.new" "$PRINTER_CFG"
fi
rm -f "${PRINTER_CFG}.m1d_afc.bak"

msg "Removing the Klipper modules"
unlink_ours

msg "Restarting Klipper"
sudo systemctl stop klipper
# While Klipper is off: AFC would write its records again
python3 "${REPO_DIR}/scripts/clear_afc_lane_data.py" "$URL" \
    || warn "delete the T<n> keys of Moonraker's lane_data yourself"
sudo systemctl start klipper

if [ "$purge" = 1 ]; then
    if [ -d "${AFC_DIR}/.git" ] && [ -z "$(git -C "$AFC_DIR" status --porcelain --untracked-files=no)" ]; then
        msg "Deleting ${AFC_DIR}"
        rm -rf "$AFC_DIR"
    elif [ -e "$AFC_DIR" ]; then
        warn "kept ${AFC_DIR}: it has changes of yours"
    fi
    if [ -d "$AFC_CFG" ]; then
        removed="${AFC_CFG}.removed-$(date +%Y%m%d-%H%M%S)"
        mv "$AFC_CFG" "$removed"
        msg "Kept your AFC config as ${removed}"
    fi
fi
wait_ready || die "Klipper doesn't start; see what it says above"
msg "Done. You can delete ${REPO_DIR} now."
