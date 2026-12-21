#!/usr/bin/env bash
#
# nix-reinstall.sh — tear down the broken namespaced nix install and replace it
# with a real, systemd-managed multi-user install that ALL mount namespaces
# (including the systemd GitHub Actions runners) can see.
#
# Background: the previous install put the nix store inside a private mount
# namespace (an ephemeral sandbox). The daemon + store survived only in that
# namespace; the host root namespace — where systemd and every self-hosted
# runner live — saw only an empty /nix. That is why the `harden` signoff job
# could never find the OpenROAD/LibreLane toolchain.
#
# IMPORTANT: run this from a REAL host terminal (or via `! bash ops/nix-reinstall.sh`
# in the Claude Code session). It MUST run in the host root mount namespace.
# The script aborts if it detects it is inside a sandbox namespace, because an
# install done there would silently evaporate — the exact bug we are fixing.
#
set -euo pipefail

log()  { printf '\n\033[1;34m==>\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m[warn]\033[0m %s\n' "$*"; }
die()  { printf '\033[1;31m[fatal]\033[0m %s\n' "$*" >&2; exit 1; }

# ---------------------------------------------------------------------------
# 0. Safety: must be root-capable and must be in the HOST root mount namespace
# ---------------------------------------------------------------------------
[ "$(id -u)" -eq 0 ] || SUDO="sudo" && SUDO="${SUDO:-}"
if [ "$(id -u)" -ne 0 ]; then
  command -v sudo >/dev/null || die "need root or sudo"
  sudo -n true 2>/dev/null || warn "sudo may prompt for a password"
  SUDO="sudo"
fi

self_ns="$(readlink /proc/self/ns/mnt)"
init_ns="$($SUDO readlink /proc/1/ns/mnt)"
log "mount namespace check"
echo "    this shell : $self_ns"
echo "    PID 1 (host): $init_ns"
if [ "$self_ns" != "$init_ns" ]; then
  die "You are in a PRIVATE/sandbox mount namespace, not the host root namespace.
      Installing nix here would NOT persist to the systemd runners — it is the
      exact failure mode this script exists to fix. Re-run from a real host
      terminal (or via '! bash ops/nix-reinstall.sh' in the Claude Code session)."
fi
log "OK: running in the host root mount namespace."

# ---------------------------------------------------------------------------
# 1. Tear down the broken install
# ---------------------------------------------------------------------------
log "Stopping any stray nix-daemon processes"
# The orphaned daemon (e.g. PID 418693) lives in a private namespace; just kill
# all nix-daemon processes. Nothing depends on the empty host-side store.
if pgrep -x nix-daemon >/dev/null 2>&1; then
  $SUDO pkill -TERM -x nix-daemon || true
  sleep 2
  $SUDO pkill -KILL -x nix-daemon 2>/dev/null || true
else
  echo "    none running"
fi

log "Stopping/removing any nix-daemon systemd units"
for unit in nix-daemon.service nix-daemon.socket; do
  if $SUDO systemctl list-unit-files 2>/dev/null | grep -q "^$unit"; then
    $SUDO systemctl disable --now "$unit" 2>/dev/null || true
  fi
done

log "Unmounting anything left mounted under /nix"
# Reverse order so nested mounts come off first. Safe no-op if nothing is mounted.
if mount | grep -q ' /nix'; then
  mount | awk '$3 ~ /^\/nix/ {print $3}' | sort -r | while read -r mp; do
    $SUDO umount -l "$mp" 2>/dev/null || warn "could not unmount $mp"
  done
fi

log "Removing nix directories and config"
$SUDO rm -rf /nix /etc/nix
$SUDO rm -f  /etc/profile.d/nix.sh /etc/profile.d/nix-daemon.sh
$SUDO rm -rf /root/.nix-profile /root/.nix-defexpr /root/.nix-channels \
             /root/.cache/nix /root/.local/state/nix 2>/dev/null || true
rm -rf "$HOME/.nix-profile" "$HOME/.nix-defexpr" "$HOME/.nix-channels" \
       "$HOME/.cache/nix" "$HOME/.local/state/nix" 2>/dev/null || true

log "Restoring shell rc backups left by a previous installer (if any)"
for f in /etc/bash.bashrc /etc/bashrc /etc/zshrc /etc/profile /etc/bashrc.local; do
  if [ -e "${f}.backup-before-nix" ]; then
    $SUDO mv -f "${f}.backup-before-nix" "$f"
    echo "    restored $f"
  fi
done

log "Removing nixbld build users and group (if present)"
for u in $(getent passwd | awk -F: '/^nixbld/{print $1}'); do
  $SUDO userdel "$u" 2>/dev/null || true
done
if getent group nixbld >/dev/null 2>&1; then
  $SUDO groupdel nixbld 2>/dev/null || true
fi

log "Teardown complete. Verifying clean slate."
[ ! -e /nix ] && echo "    /nix removed" || warn "/nix still present"
pgrep -x nix-daemon >/dev/null 2>&1 && warn "a nix-daemon is still running" || echo "    no nix-daemon running"

# ---------------------------------------------------------------------------
# 2. Fresh multi-user, systemd-managed install (Determinate Systems installer)
# ---------------------------------------------------------------------------
log "Installing nix (Determinate Systems installer, systemd init)"
# --init systemd        -> installs a real nix-daemon.service/.socket unit
# --no-confirm          -> non-interactive
# The store lands on real disk in the host root namespace, visible everywhere.
curl --proto '=https' --tlsv1.2 -sSf -L https://install.determinate.systems/nix \
  | $SUDO sh -s -- install linux --init systemd --no-confirm

# ---------------------------------------------------------------------------
# 2b. Add the LibreLane / nix-eda binary cache (FOSSi Foundation)
# ---------------------------------------------------------------------------
# Without this substituter a cold store builds the EDA toolchain from source;
# in particular iverilog's self-test fails 1/297 cases and fails the whole
# harden devshell. The cache serves prebuilt iverilog/openroad/magic/etc.
# Values are LibreLane's own (docs/source/installation/nix_installation/* and
# .github/actions/setup_nix/action.yml). Determinate owns /etc/nix/nix.conf and
# overwrites it, so user config goes in /etc/nix/nix.custom.conf (it !includes it).
log "Configuring LibreLane (FOSSi) binary cache in /etc/nix/nix.custom.conf"
fossi_sub="https://nix-cache.fossi-foundation.org"
fossi_key="nix-cache.fossi-foundation.org:3+K59iFwXqKsL7BNu6Guy0v+uTlwsxYQxjspXzqLYQs="
custom=/etc/nix/nix.custom.conf
$SUDO touch "$custom"
if ! $SUDO grep -qF "$fossi_sub" "$custom" 2>/dev/null; then
  $SUDO tee -a "$custom" >/dev/null <<EOF
# LibreLane / nix-eda binary cache (FOSSi Foundation) — added by ops/nix-reinstall.sh
extra-substituters = $fossi_sub
extra-trusted-public-keys = $fossi_key
EOF
  echo "    added FOSSi cache substituter + trusted key"
else
  echo "    FOSSi cache already configured"
fi
log "Restarting nix-daemon to pick up the custom config"
$SUDO systemctl restart nix-daemon.service && echo "    nix-daemon restarted"

# ---------------------------------------------------------------------------
# 3. Verify the install is real and visible to the host namespace
# ---------------------------------------------------------------------------
log "Verifying install"
nix_profile=/nix/var/nix/profiles/default/etc/profile.d/nix-daemon.sh
[ -f "$nix_profile" ] || die "profile script missing: $nix_profile"
# shellcheck source=/dev/null
. "$nix_profile"

command -v nix >/dev/null || die "nix not on PATH after sourcing profile"
echo "    nix version : $(nix --version)"

store_paths="$($SUDO ls /nix/store 2>/dev/null | wc -l)"
echo "    /nix/store paths: $store_paths"
[ "$store_paths" -gt 0 ] || warn "store is empty (expected some bootstrap paths)"

if nix show-config 2>/dev/null | grep -q 'nix-cache.fossi-foundation.org'; then
  echo "    FOSSi binary cache active in effective config ✔"
else
  warn "FOSSi cache not in effective config — harden may build EDA tools from source"
fi

if $SUDO systemctl is-active --quiet nix-daemon.service; then
  echo "    nix-daemon.service: active (systemd-managed) ✔"
else
  warn "nix-daemon.service not active — check 'systemctl status nix-daemon'"
fi

# Confirm a running runner's namespace can see the populated store.
# The runner's unit is actions.runner.<owner>-<repo>.<runner-name>.service;
# set RUNNER_SERVICE to pick one when the host runs more than one.
RUNNER_SERVICE="${RUNNER_SERVICE:-$(systemctl list-units --type=service --all --plain --no-legend \
        'actions.runner.*TapeWright*' 2>/dev/null | awk 'NR==1{print $1}' || true)}"
rpid=""
[ -n "${RUNNER_SERVICE:-}" ] && rpid="$(systemctl show -p MainPID --value "$RUNNER_SERVICE" 2>/dev/null || true)"
if [ -n "${rpid:-}" ] && [ "$rpid" != "0" ]; then
  runner_paths="$($SUDO ls "/proc/$rpid/root/nix/store" 2>/dev/null | wc -l)"
  echo "    runner (PID $rpid) sees /nix/store paths: $runner_paths"
  [ "$runner_paths" -gt 0 ] && echo "    runner can see the store ✔" \
                            || warn "runner still cannot see the store"
fi

log "Done. The harden/signoff workflow should now find nix-shell on the runner."
echo "Note: running services capture env at start. The harden job sources the nix"
echo "profile in-step, so no restart is required, but you may restart the runner"
echo "to pick up nix on its default PATH:"
echo "    sudo systemctl restart ${RUNNER_SERVICE:-actions.runner.<owner>-TapeWright.<runner-name>.service}"
