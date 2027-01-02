# Plan for the box and its apps (2026-12-28)

Goal: open source apps for Jetson Orin NX, one deck to run them, shared parts written once.

## Roadmap, highest first (owner, 2026-12-31)

| Priority | What | State |
|---|---|---|
| 1 | **Apps that fit a mobile phone.** NVS: all pages since its 0.14.0. Deck and MeetBox have phone layouts. Left: look at all three on a real phone | Waits for the look on a phone |
| 2 | **PC versions: Intel processor and NVIDIA card.** VLM should run as it is. Deck: installer, hardware check, load figures (small). MeetBox: speech and translation engine built for PC, camera program for PC, faces without the DLA (medium). NVS: installer, recorder image for PC, detector and Image to Text built on the PC base, video decoding (medium to large). NanoSAM: new PC container (medium). MeetBox first | Not started. Read from the files, not tested. Needs a PC to test on: Ubuntu 22.04, card with 8 GB or more |
| Later, low | **Less crowded design for all apps** (Deck, NVS, MeetBox), once everything is stable (owner, 12-31). Gaps 16 px between pictures, 24 px between cards, 40 px between sections, at least 32 px at the sides; five text sizes only: 12, 14, 16, 20, 28; one thin border per card, no lines inside; colour only where it means something. All technical details stay | Drawn, not built |
| Later, low | **System Alerts on the phone when the Deck is not open** (Telegram first, or email). Until then they show only in the Deck and on the Device page of the apps (owner, 2027-01-02) | Not started |

## Steps

| Step | What | State |
|---|---|---|
| 1 | Deck: start, open, turn off, memory back; Device page; projects page | Built 2026-12-28 |
| 2 | NVS: Box LEDs, About page, specification on the box, "not while MeetBox runs" | Built 2026-12-29 (NVS 0.10.0) |
| 3 | Name, then the online repository of the deck | Done 2026-12-31: ConanChang728/deck, public |
| 4 | VLM: left as it is, its page shows how to install and run it in a terminal | Built 2026-12-31. Owner starts its installer (password, 7 GB) |
| 5 | NanoSAM: the same way. Its installer restarts Docker: quit NVS and MeetBox first | Built 2026-12-31, installer not tried here |
| 6 | MeetBox open source: license, Demo2 out of the git history, small image without the whole JetPack | Public since 0.9.3, without Demo2. License Apache-2.0 since 0.10.0 (2027-01-02). The small image is left |
| 6b | Install on a new box: package, check, % bar, address .88 (owner, 12-30). The deck ends where the app opens in the browser | Built 2026-12-30, owner tests on a second box. Next package: "ready" only when the main parts work (`parts` in app.json), address for other devices, `scripts/make-package --customer` without private things. Open for a customer: images built from the clean copies, new NVS pictures |
| 6c | "Install Scripts" instead of the one-click install (owner, 12-31): after the check the page shows one command and the single steps to copy | Built 2026-12-31 for MeetBox, VLM and NanoSAM. NVS when it is public. One-click install kept, switched off |
| 7 | Sign-in for the deck, then other devices on the office network | When needed |
| 8 | Other hardware: write down what each app needs, try on a second Jetson | Needs the hardware |
| 9 | ConanWeb: only a link now. Merging = the cloud side for several boxes | Later |

Rules: the box's own settings (lights) belong to the deck, apps show the same ones. A shared part is written in `shared/`, then taken over by each app. One large app at a time.
