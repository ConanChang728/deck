#!/bin/sh
# Deck - Copyright (C) 2026 Conan Chang - SPDX-License-Identifier: AGPL-3.0-or-later
# First settings of MeetBox on a new box. Runs in the folder of MeetBox. The answer comes from the page of the deck: ASK_OPEN = box or all.
set -e
echo "@ 20 Making the settings"
[ -f .env ] || cp .env.example .env
case "$ASK_OPEN" in all) h= ;; *) h=127.0.0.1 ;; esac
sed -i "s|^MB_HOST=.*|MB_HOST=$h|" .env
for v in MB_LED:sys-led/brightness MB_LED_WIFI:wlan-led; do   # a light that this box does not have: no line, else docker makes a folder of that name
  d=$(readlink -f "/sys/class/leds/${v#*:}" 2>/dev/null || true); n=${v%%:*}
  if [ -n "$d" ] && [ -e "$d" ]; then sed -i "s|^$n=.*|$n=$d|" .env; else sed -i "/^$n=/d" .env; fi
done
mkdir -p data models/added "$HOME/Documents/MeetBox"
echo "@ 80 Making the icon"
sh scripts/install-launcher.sh >/dev/null 2>&1 || true
echo "@ 100 Done"
