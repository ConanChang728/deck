#!/bin/sh
# Deck - Copyright (C) 2026 Conan Chang - SPDX-License-Identifier: AGPL-3.0-or-later
# First settings of NVS on a new box, as its own install.sh makes them, but without sudo and without questions. Runs in the folder of NVS.
# The answers come from the page of the deck: ASK_ADMIN, ASK_PASSWORD, ASK_VIDEO. "@ 40 words" = 40 % of this step done. Files that are there are kept.
set -e; DIR=$(pwd); IMG=nvs-setup:0.3.0; U="$(id -u):$(id -g)"
echo "@ 5 Making the settings"
if ! mkdir -p "$ASK_VIDEO" 2>/dev/null || [ ! -w "$ASK_VIDEO" ]; then   # a disk that belongs to root: a throwaway container without network makes this one folder
  docker run --rm --pull=never --network none -v "$(dirname "$ASK_VIDEO"):/at" --entrypoint sh $IMG -c 'mkdir -p "/at/$1" && chown "$2" "/at/$1"' sh "$(basename "$ASK_VIDEO")" "$U"
fi
[ -f .env ] || cp .env.example .env
put() { v=$(printf '%s' "$2" | sed 's/[&|\\]/\\&/g'); if grep -q "^$1=" .env; then sed -i "s|^$1=.*|$1=$v|" .env; else echo "$1=$2" >> .env; fi; }
put FRIGATE_STORAGE_PATH "$ASK_VIDEO"; put COMPOSE_PROFILES text
for n in 1 2; do d=/dev/nvme$((n - 1)); [ -e $d ] || d=/dev/null; put NVS_SSD$n $d; done
for v in NVS_LED:sys-led/brightness NVS_LED_WIFI:wlan-led; do d=$(readlink -f "/sys/class/leds/${v#*:}" 2>/dev/null || true); [ -n "$d" ] && [ -e "$d" ] || d=/dev/null; put "${v%%:*}" "$d"; done
[ -f config/frigate/config.yml ] || cp config/frigate/config.template.yml config/frigate/config.yml
[ -f config/frigate/nvs_cameras.json ] || echo '{}' > config/frigate/nvs_cameras.json
mkdir -p secrets config/nvs/sysinfo config/mosquitto/data; chmod 700 secrets config/nvs
NVS_AUTH_DIR="$DIR/config/nvs" python3 -B - "$DIR/setup" <<'P'
import os, sys
sys.path.insert(0, sys.argv[1]); import auth
a = auth.Auth()
if not any(u["role"] == "admin" for u in a.users()): a.create_user(os.environ["ASK_ADMIN"], os.environ["ASK_PASSWORD"], "admin")
P
if [ ! -f compose.override.yaml ]; then   # starts by hand only, never with the box
  { echo 'services:'; for s in frigate setup mosquitto sysinfo detector bridge clip vlm; do printf '  %s:\n    restart: "no"\n' $s; done; } > compose.override.yaml
fi
echo "@ 20 Preparing the picture search"
( while sleep 3; do [ -s models/clip_b32_image.engine ] && { echo "@ 65 Preparing the search by words"; break; }; done ) & W=$!   # the first of two parts, one to two minutes each
sh scripts/get_clip.sh >/dev/null 2>&1 || true
kill $W 2>/dev/null || true
[ -s models/clip_b32_image.engine ] && [ -s models/clip_b32_text.engine ] || echo "Search by words is not ready yet: run scripts/get_clip.sh in the folder of NVS"
echo "@ 95 Making the icon"
sh scripts/install-launcher.sh >/dev/null 2>&1 || true
echo "@ 100 Done"
