# Deck (working name, v0.1)

One page for the apps of a Jetson device: start an app, open it, turn it off and get its memory back. Page: `http://localhost:8080`.

## Install
You need a Jetson with JetPack 6.2, signed in as your normal user, and internet. Open a terminal on it, paste this line and press Enter:

    wget -qO- https://conan.up.railway.app/app/deck.sh | bash

The website sends it on to the file on GitHub. If the website does not answer, this is the same:

    wget -qO- https://raw.githubusercontent.com/ConanChang728/deck/main/scripts/get | bash

Then open http://localhost:8080 on the device. There is a Deck icon on the desktop too.

The line installs git if it is missing (it may ask for the password of the device), puts the Deck into `~/deck` and starts it. By hand it is the same: `sudo apt install -y git`, `git clone https://github.com/ConanChang728/deck.git ~/deck`, `~/deck/scripts/deck install`.

The Deck uses about 15 MB of memory. It starts when you sign in. It never starts an app by itself.

**Update later:** press Update at the top of the page. The button is there when a newer version is on GitHub. Your apps, settings and usage chart stay. The line above does the same, from any folder. Both stop and change nothing when `~/deck` holds work of your own.

**Remove:** `~/deck/scripts/deck remove`, then delete the folder `~/deck`. The apps stay as they are.

### The apps
Press Install at an app. The Deck first checks whether this device can run it. Then press **Install Scripts**: the page shows one command that does everything, and below it the same in single steps, each with a line that says what it does and a Copy button. You paste them into a terminal on the device. The Deck itself installs nothing. It sees when the app is there and shows Start.

| App | What the script loads |
|---|---|
| MeetBox | About 11 GB from GitHub, Hugging Face and NVIDIA. Then the device builds it. 45 minutes to 2 hours, calculated, not measured yet |
| VLM | About 7 GB, 30 to 45 minutes (by its README). Runs without Docker |
| NanoSAM | About 10 GB, most of it at the first start. Its installer sets Docker up |
| Edge AI NVS | **Not public yet.** Its script comes here when it is |

The commands stand in `apps/*/app.json` under `scripts`. `~/deck/scripts/setup-device build` gets a new device ready: Docker, Docker Compose, Docker's builder, git and NVIDIA's parts.

**Switched off since 2026-12-31:** the install by one click, from the internet (`docs/ONLINE.md`) or from a folder `deck-package`. It is still in the code: `"one_click": true` in `deck.json` brings it back.

The folder can also bring the Deck itself: `bash deck-package/install.sh` brings the Deck from the folder too, and suggests a fixed address that ends in .88 (the way back: `~/deck/scripts/deck address back`).

## What it does
- **Apps:** a picture, what it does, Start / Open / Quit. The device has 16 GB for everything, so one large app runs at a time: starting another one asks first. An app that says it is busy (a meeting runs) is never closed.
- **Install:** a check of the hardware, then the commands to copy (see above).
- **VLM and NanoSAM:** left as they are. When one is installed, its page shows the commands to start and stop it in a terminal, and its README (`apps/*/README.md`, a copy from GitHub). The Deck sees whether it runs, and opens it; it does not start or stop it (`cli` in `app.json`).
- **Device:** "All normal", or "Problem found" with the problem named: Docker or a part of a running app does not work, a disk is missing or almost full, no memory left, too hot, the power limit was reached in the last 10 minutes, no USB microphone for MeetBox (`trouble()` in `shared/device.py`, looked at every 10 seconds). **System Alerts** lists each of them with its times for 30 days, a power peak is one of them; "More…" opens the page with all. Then a summary in sentences: what the device is, which apps it can run, and which camera, microphone or screen is not detected yet (`tell()` in `check.py`, from `limits` in `app.json`; ONVIF cameras answer a search once a minute). The same facts are asked about before an install. Then processor, GPU, memory, storage and temperature now, and as a chart over 1 hour, 24 hours or 7 days (`device.py`, kept in `data/usage.db`). Below it what fills the disks (counted every 10 minutes), and the settings: the two lights can be switched; time, network and system are shown.
- **Projects:** what is new on GitHub, and which shared features an app still misses.

## Ports
| Port | Used by |
|---|---|
| 8080 | Deck |
| 80 | NVS (its page) |
| 5000, 8554, 8971, 1883, 5056 | NVS inside the device only (5000 is Frigate) |
| 8555 | NVS, live video |
| 8090 | MeetBox. VLM wants the same one: change it before both are used |
| 8091 to 8093 | MeetBox inside the device only |
| 7860 | NanoSAM |

## Add an app
Make a folder in `apps/` with `app.json` and pictures; look at `apps/meetbox`. It needs a command to start, a command to turn off that gives all memory back, the names of its containers, and an address that answers when it is ready. `needs` is the text on its box. For Install it also needs `limits` (for the check), `install` (images, model files, questions) and a `setup.sh`. `apps.local/` is for apps that should not be in git. Then `systemctl --user restart deck`.

## Who can open it
The device itself and the owner's Tailscale devices. There is no sign-in, so it never listens on the office network. Only commands written in `app.json` are run, and only when the press comes from its own page.

## Shared parts
`shared/` is what the apps have in common: the Device page (`device-page.js`) with its figures (`device.py`, `box.py`), see `shared/README.md`. `shared/shared.json` lists what every app should have; the page Projects shows where it is missing.

## Tests
`python3 tests/test_deck.py` (30 s), `sh tests/ui.sh` (a real browser, a minute) and `bash tests/address.sh` (the fixed address, in a pretend network). All use pretend apps.

## Hardware
Tested on one device: E5-N (EEP-150N), Jetson Orin NX 16 GB, JetPack 6.2. Not tried on others.

## License
AGPL-3.0 or later, see `LICENSE`. The folder `shared/` is Apache-2.0, see `shared/LICENSE`, so that every app may hold a copy of it. Each app has its own license.
