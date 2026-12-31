DECK PACKAGE: the deck, Edge AI NVS and MeetBox for a new Jetson box

The box needs
- Jetson Orin NX with JetPack 6.2, and a user that you can sign in with
- a screen, a keyboard and a mouse, for the installation
- internet
- 100 GB of free storage for both apps. NVS alone needs 60 GB, MeetBox alone 40 GB
For NVS: IP cameras, and better a second disk for the video. For MeetBox: a microphone.

Steps
1. Copy this whole folder to the box (network or USB stick), or leave it on the stick and use it from there.
2. On the box, open a terminal and type:       bash ~/deck-package/install.sh
   (from a stick, or with another folder name: type bash and a space, then pull install.sh into the window)
3. Type the password of the box once.
4. It suggests a fixed address that ends in .88. Press Enter to take it, or type another one, or "no".
5. The deck opens: http://localhost:8080 . Press Install at NVS or MeetBox. A check runs first.
6. When it says "installed and ready", press Open. It also shows the address for your other devices.

How long it takes (measured without the graphics chip, so take it as a rough guide)
- The deck itself: a few minutes
- NVS: about 15 minutes. After that its AI gets ready by itself, 20 to 40 minutes, only the first time
- MeetBox: about 6 minutes

Good to know
- Only one of the two apps runs at a time: the memory is not enough for both. The deck asks before it closes one.
- The deck opens only on the box itself. NVS opens on every device of your network, with its own sign-in.
- MeetBox has no password. It opens only on the box, unless you choose "every device" when you install it.
- Back to the old address: ~/deck/scripts/deck address back

Private: this folder contains software that is not public. Do not pass it on.
