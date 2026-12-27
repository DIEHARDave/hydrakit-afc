#!/bin/bash
# hydrakit-afc installer: AFC-Klipper-Add-On on the Sovol M1D's stock Klipper.
# Run it on the printer as the user Klipper runs as (sovol), not root.
# Running it again is safe: it repairs links and keeps your AFC config.
#
#   install.sh                  install, update or repair
#   install.sh --reset-config   the same with a fresh AFC config (yours is kept
#                               as AFC.backup-<date>)
#
# Environment: PRINTER_DATA (default ~/printer_data), KLIPPER_DIR (default
# ~/klipper), AFC_DIR (default ~/AFC-Klipper-Add-On).
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
. "${REPO_DIR}/scripts/common.sh"
AFC_REPO="https://github.com/AFCProject/AFC-Klipper-Add-On.git"

reset=0
case "${1:-}" in
    "") ;;
    --reset-config) reset=1 ;;
    -h|--help) sed -n '2,12p' "$0"; exit 0 ;;
    *) die "unknown option $1 (see --help)" ;;
esac

# --- Checks: nothing is changed before all of them pass -------------------------
[ "$(id -u)" -ne 0 ] || die "run as the user Klipper runs as (sovol), not root"
for tool in git curl python3; do
    command -v "$tool" > /dev/null || die "$tool not found"
done
[ -d "$EXTRAS" ] || die "no Klipper at ${KLIPPER_DIR} (set KLIPPER_DIR)"
[ -f "$PRINTER_CFG" ] || die "${PRINTER_CFG} not found (set PRINTER_DATA)"
[ -f "$MOONRAKER_CONF" ] || die "${MOONRAKER_CONF} not found (set PRINTER_DATA)"
[ -f "${EXTRAS}/nozzle_changer.py" ] && grep -qs '^\[flexible_extruder\]' "${CONFIG_DIR}"/*.cfg \
    || die "this is not a Sovol M1D with its stock Klipper"
if [ -d "$AFC_CFG" ] && [ ! -f "${AFC_CFG}/M1D_AFC.cfg" ]; then
    die "${AFC_CFG} is another AFC setup's config; move it away first"
fi
if grep -hs '^\[AFC\]' "${CONFIG_DIR}"/*.cfg > /dev/null \
        || grep '^\[include AFC' "$PRINTER_CFG" | grep -qvxF "$INCLUDE"; then
    die "printer.cfg already loads another AFC setup; remove it first"
fi
for f in "${EXTRAS}"/AFC*.py "${EXTRAS}/m1d_afc.py"; do
    [ ! -e "$f" ] || [ -L "$f" ] || die "$f is a file of another AFC setup; remove it first"
done
check_idle

# --- AFC-Klipper-Add-On ---------------------------------------------------------
# At the commit this version was tested with: m1d_afc.py reaches into AFC, so
# there is no Moonraker entry which would update AFC on its own.
commit=$(cat "${REPO_DIR}/AFC_COMMIT")
if [ ! -d "${AFC_DIR}/.git" ]; then
    [ ! -e "$AFC_DIR" ] || die "${AFC_DIR} exists but is not a git clone; move it away first"
    msg "Cloning AFC-Klipper-Add-On"
    git clone --quiet --no-checkout "$AFC_REPO" "$AFC_DIR.new"
    git -C "$AFC_DIR.new" -c advice.detachedHead=false checkout --quiet "$commit"
    mv "$AFC_DIR.new" "$AFC_DIR"
elif [ "$(git -C "$AFC_DIR" rev-parse HEAD)" != "$commit" ]; then
    [ -z "$(git -C "$AFC_DIR" status --porcelain --untracked-files=no)" ] \
        || die "${AFC_DIR} has changes of yours; undo or move them first"
    msg "Moving AFC-Klipper-Add-On to the tested commit"
    git -C "$AFC_DIR" cat-file -e "${commit}^{commit}" 2> /dev/null \
        || git -C "$AFC_DIR" fetch --quiet "$AFC_REPO" "$commit"
    git -C "$AFC_DIR" -c advice.detachedHead=false checkout --quiet "$commit"
fi
msg "AFC-Klipper-Add-On $(git -C "$AFC_DIR" log -1 --format='%h %cs')"

# --- Config -----------------------------------------------------------------------
if [ "$reset" = 1 ] && [ -d "$AFC_CFG" ]; then
    backup="${AFC_CFG}.backup-$(date +%Y%m%d-%H%M%S)"
    mv "$AFC_CFG" "$backup"
    mkdir -p "$AFC_CFG"
    # (what AFC knows about the lanes isn't config: spools, loaded heads)
    cp -p "$backup"/AFC.var.* "$AFC_CFG/" 2> /dev/null || true
    msg "Kept your AFC config as ${backup}"
fi
mkdir -p "$AFC_CFG"
for f in "${REPO_DIR}"/config/AFC/*.cfg; do
    dst="${AFC_CFG}/$(basename "$f")"
    if [ -f "$dst" ]; then
        cmp -s "$f" "$dst" || [ "$(basename "$f")" = AFC.cfg ] \
            || warn "kept your $(basename "$f"), which differs from this version's"
        continue
    fi
    sed "s|/home/sovol/printer_data/config|${CONFIG_DIR}|" "$f" > "$dst"
    if [ "$(basename "$f")" = AFC.cfg ] && [ "$PORT" != 7125 ]; then
        sed -i "s|^VarFile:|moonraker_port: ${PORT}\nVarFile:|" "$dst"
    fi
done
[ -f "${AFC_CFG}/AFC.var.unit" ] || echo '{}' > "${AFC_CFG}/AFC.var.unit"

# --- Klipper ----------------------------------------------------------------------
msg "Linking the Klipper modules"
for f in "${AFC_DIR}"/extras/AFC*.py "${REPO_DIR}/extras/m1d_afc.py"; do link "$f"; done
unlink_ours dead

if ! grep -qxF "$INCLUDE" "$PRINTER_CFG"; then
    msg "Including the config in printer.cfg"
    cp -p "$PRINTER_CFG" "${PRINTER_CFG}.m1d_afc.bak"
    # After Sovol's macros (AFC takes over some), above SAVE_CONFIG's block
    awk -v inc="$INCLUDE" -v mark="$SAVE_MARK" '
        !done && index($0, mark) == 1 { print inc; done = 1 }
        { print }
        END { if (!done) print inc }' "${PRINTER_CFG}.m1d_afc.bak" > "${PRINTER_CFG}.new"
    chmod --reference="$PRINTER_CFG" "${PRINTER_CFG}.new"
    mv "${PRINTER_CFG}.new" "$PRINTER_CFG"
fi

check_idle      # (cloning took a while)
msg "Restarting Klipper"
sudo systemctl restart klipper
if ! wait_ready; then
    die "AFC is installed, but Klipper doesn't start. ${REPO_DIR}/uninstall.sh takes it out again."
fi
msg "Done. AFC_HEAD_STATUS in the console shows the seven heads."
