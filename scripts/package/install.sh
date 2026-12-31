#!/bin/bash
# Deck - Copyright (C) 2026 Conan Chang - SPDX-License-Identifier: AGPL-3.0-or-later
# Puts the deck on a new Jetson box. Run it on the box itself:   bash install.sh
# It asks once for the password of the box. Safe to run again. It does not touch the apps that are there.
HERE="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
die() { echo; echo "STOPPED: $*"; exit 1; }
ok() { echo "  ok: $*"; }
if [ "$(id -u)" != 0 ]; then echo "The deck needs the password of this box once, to set up Docker."; exec sudo bash "$HERE/install.sh" "$@"; fi
U="${SUDO_USER:-}"; { [ -n "$U" ] && [ "$U" != root ]; } || die "run it as the normal user of the box, without sudo:  bash install.sh"
H="$(getent passwd "$U" | cut -d: -f6)"; I="$(id -u "$U")"
as() { sudo -u "$U" -H env XDG_RUNTIME_DIR="/run/user/$I" DBUS_SESSION_BUS_ADDRESS="unix:path=/run/user/$I/bus" DISPLAY="$DISPLAY" XAUTHORITY="$XAUTHORITY" "$@"; }

echo "1 of 4  Checking"
[ "$(uname -m)" = aarch64 ] && grep -q '^# R36' /etc/nv_tegra_release 2>/dev/null || die "this box needs JetPack 6.2 (Jetson Linux 36.4). Found: $(head -c 40 /etc/nv_tegra_release 2>/dev/null || echo "no Jetson Linux")"
[ -f "$HERE/deck.tar" ] && [ -d "$HERE/blobs" ] || die "the folder is not complete. Copy the whole folder deck-package again"
ok "Jetson Linux $(sed -n '1s/^# R\([0-9]*\).*REVISION: *\([0-9.]*\).*/\1.\2/p' /etc/nv_tegra_release)"

echo "2 of 4  Docker and the graphics chip"
T="$(mktemp -d)"; tar -xOf "$HERE/deck.tar" scripts/setup-device > "$T/setup-device" && SUDO_USER="$U" bash "$T/setup-device" || exit 1
rm -rf "$T"
ok "$(docker --version | cut -d, -f1), with the graphics chip"

echo "3 of 4  The deck"
as mkdir -p "$H/deck/data" && as tar -xf - -C "$H/deck" < "$HERE/deck.tar" || die "the deck could not be copied to $H/deck"
as tee "$H/deck/data/package" >/dev/null <<< "$HERE"
python3 - "$HERE" <<'P' | docker load >/dev/null || echo "  note: the switch for the lights of the box will not work"
import io, json, pathlib, sys, tarfile
d = pathlib.Path(sys.argv[1]); p = json.loads((d / "apps/deck.json").read_text())["images"]; t = tarfile.open(fileobj=sys.stdout.buffer, mode="w|")
def add(n, b): i = tarfile.TarInfo(n); i.size = len(b); t.addfile(i, io.BytesIO(b))
add("oci-layout", b'{"imageLayoutVersion":"1.0.0"}'); add("index.json", json.dumps({"schemaVersion": 2, "manifests": p["index"]}).encode()); add("manifest.json", json.dumps(p["manifest"]).encode())
for n, _ in p["blobs"]: add("blobs/sha256/" + n, (d / "blobs" / n).read_bytes())
t.close()
P
[ -S "/run/user/$I/bus" ] || { loginctl enable-linger "$U"; for _ in 1 2 3 4 5 6 7 8 9 10; do [ -S "/run/user/$I/bus" ] && break; sleep 1; done; }
as "$H/deck/scripts/deck" install || die "the deck did not start"
for _ in $(seq 20); do curl -fsS -m 2 -o /dev/null http://localhost:8080/ 2>/dev/null && break; sleep 1; done
curl -fsS -m 2 -o /dev/null http://localhost:8080/ || die "the page of the deck does not answer. Look at: journalctl --user -u deck"
ok "the deck runs"

echo "4 of 4  The address of this box"
"$H/deck/scripts/address"
echo; echo "Ready. On this box open  http://localhost:8080  and press Install at an app."
[ -n "$DISPLAY$WAYLAND_DISPLAY" ] && as setsid xdg-open http://localhost:8080 >/dev/null 2>&1 &
exit 0
