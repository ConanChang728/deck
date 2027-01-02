# What the apps share

The Device page (figures, usage chart, System Alerts, disks, settings) is one file, `device-page.js`. Every app shows the same page with the same figures: they come from the Deck on this device.

License of this folder: Apache-2.0, see `LICENSE` here. Copyright (C) 2026 Conan Chang. The rest of the Deck is AGPL-3.0 or later.

## Put it into an app

In the page:

    <script src="/shared/device-page.js"></script>
    <device-page leds></device-page>

- `base`: where its data is, `/shared/device` unless given.
- `leds`: this user may switch the lights. Without it the page only shows them.
- `view="alerts"`: the page with all System Alerts. "More…" and "Back to Device" change it by themselves. An app with its own addresses listens to the event `view` (`detail`: `"alerts"` or `""`), calls `preventDefault()` and changes the address itself.
- The event `notice` (`detail`: `{text, bad}`) is a short message. `preventDefault()` when the app shows it itself.
- The property `fetch`: a function like the browser's, for an app that needs its own headers. Set it on the element, for example `el.fetch = (url, o) => ...`.
- It follows the light or dark colours of the app through CSS `color-scheme`. An app that is always light sets `device-page { color-scheme: light }`. Nothing else of the app's styles reaches it.

The app's server passes these on to `http://127.0.0.1:8080`, the same path, query and answer, after its own sign-in:

| Address | |
|---|---|
| `GET /shared/device-page.js` | the page |
| `GET /shared/device/state` `summary` `usage` `alerts` `disks` `settings` | its figures |
| `POST /shared/device/light` | `{"which": "box" or "wifi", "on": true or false}` |

- Every answer of the Deck has the header `x-deck: 1`. Without it, something else has the port: then the app's own copy answers, see below.
- Send the header `x-deck: 1` with the POST, and do not pass on `Origin` or `Host`.
- The Deck switches a light through the app's own `/api/light`, when app.json names it under `lights`. So the app's server gets that call while its own one still waits: it must be able to answer two at once, and `/api/light` must not be passed on to the Deck.

## On a device without the Deck

Copy the folder `shared/` into the app (`box.py`, `device.py`, `device-page.js`). Python only, nothing to install, and it runs in a container:

    from shared.device import Device
    d = Device("/data/device", lambda: ["MeetBox"])   # its own folder for the figures; the names of what runs
    d.start()
    code, answer = d.answer("usage", "hours=24&ma=1")  # for GET /shared/device/<what>, answer as JSON
    code, answer = d.light({"which": "wifi", "on": False})

Start it only when the Deck does not answer, so that nothing is measured twice. `lights=` takes the app's own lights, an object with `show()` and `set(which, on)`. What a container cannot see (time zone, Wi-Fi name, power mode, what fills the disk) is left out. Two things can be given to it: `DEVICE_TREE` (a mount of `/proc/device-tree`) for the name of the board, `DEVICE_SYSTEMD` (a mount of `/etc/systemd/system`) for Sleep.
