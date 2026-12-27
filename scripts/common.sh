# What install.sh and uninstall.sh share (sourced by both).

PRINTER_DATA="${PRINTER_DATA:-${HOME}/printer_data}"
KLIPPER_DIR="${KLIPPER_DIR:-${HOME}/klipper}"
AFC_DIR="${AFC_DIR:-${HOME}/AFC-Klipper-Add-On}"
CONFIG_DIR="${PRINTER_DATA}/config"
PRINTER_CFG="${CONFIG_DIR}/printer.cfg"
MOONRAKER_CONF="${CONFIG_DIR}/moonraker.conf"
EXTRAS="${KLIPPER_DIR}/klippy/extras"
EXCLUDE="${KLIPPER_DIR}/.git/info/exclude"
AFC_CFG="${CONFIG_DIR}/AFC"
INCLUDE="[include AFC/M1D_AFC.cfg]"
SAVE_MARK="#*# <---------------------- SAVE_CONFIG ---------------------->"

msg() { printf '\033[1;32m==>\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33mNOTE:\033[0m %s\n' "$*"; }
die() { printf '\033[1;31mERROR:\033[0m %s\n' "$*" >&2; exit 1; }

# Moonraker's port ([server] port in moonraker.conf)
PORT=$(awk '/^\[/ { server = ($1 == "[server]") }
            server && /^port[ \t]*[:=]/ { sub(/^port[ \t]*[:=][ \t]*/, ""); print $1; exit }' \
       "$MOONRAKER_CONF" 2> /dev/null || true)
PORT="${PORT:-7125}"
URL="http://127.0.0.1:${PORT}"

# ready, startup, error or shutdown; nothing when Moonraker doesn't answer;
# "down" when it does, and Klipper doesn't
# (|| true: the callers run with -e and pipefail, and no answer is an answer)
klipper_state() {
    { curl -s -m 5 "${URL}/server/info" 2> /dev/null || true; } | python3 -c '
import json, sys
try:
    r = json.load(sys.stdin)["result"]
except Exception:
    sys.exit()
print(r["klippy_state"] if r.get("klippy_connected") else "down")'
}

klipper_message() {
    { curl -s -m 5 "${URL}/printer/info" 2> /dev/null || true; } | python3 -c '
import json, sys
try:
    print(json.load(sys.stdin)["result"]["state_message"])
except Exception:
    pass'
}

# Stops the script while the printer prints, or when nobody can tell
check_idle() {
    local state job
    state=$(klipper_state)
    [ -n "$state" ] || die "Moonraker doesn't answer at ${URL}, so I can't tell if a print is running. Nothing was changed."
    [ "$state" = ready ] || return 0
    job=$({ curl -s -m 5 "${URL}/printer/objects/query?print_stats=state" || true; } \
        | sed -n 's/.*"state": *"\([a-z]*\)".*/\1/p')
    case "$job" in
        printing) die "a print is running. Nothing was changed; run this again after it." ;;
        paused) die "a print is paused. Nothing was changed; run this again after it." ;;
        "") die "Klipper didn't say if a print is running. Nothing was changed." ;;
    esac
}

wait_ready() {
    local i state=
    for i in $(seq 90); do
        sleep 2
        state=$(klipper_state)
        case "$state" in ready|error|shutdown) break ;; esac
    done
    if [ "$state" = ready ]; then
        msg "Klipper is ready"
        return 0
    fi
    warn "Klipper is not ready (${state:-no answer}). It says:"
    klipper_message | sed 's/^/    /'
    return 1
}

link() {        # FILE: into Klipper's extras
    local name dst
    name=$(basename "$1") dst="${EXTRAS}/$(basename "$1")"
    [ "$(readlink "$dst" 2> /dev/null)" = "$1" ] || ln -sfn "$1" "$dst"
    # Keeps Klipper's checkout from being called dirty
    if [ -d "$(dirname "$EXCLUDE")" ] \
            && ! grep -qxF "klippy/extras/${name}" "$EXCLUDE" 2> /dev/null; then
        echo "klippy/extras/${name}" >> "$EXCLUDE"
    fi
}

unlink_ours() { # [dead]: our links in Klipper's extras; dead: only those whose file is gone
    local l name
    for l in "${EXTRAS}"/*.py; do
        [ -L "$l" ] || continue
        [ "${1:-}" != dead ] || [ ! -e "$l" ] || continue
        case "$(readlink "$l")" in
            "${AFC_DIR}"/extras/*|"${REPO_DIR}"/extras/*) ;;
            *) continue ;;
        esac
        rm -f "$l"
        name=$(basename "$l")
        [ ! -f "$EXCLUDE" ] || sed -i "\|^klippy/extras/${name}\$|d" "$EXCLUDE"
    done
}
