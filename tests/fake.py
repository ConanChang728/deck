# Deck - Copyright (C) 2026 Conan Chang - SPDX-License-Identifier: AGPL-3.0-or-later
"""Two pretend apps, a pretend docker and pretend lights in an empty folder: the tests never touch the real apps."""
import hashlib, http.server, io, json, os, pathlib, shutil, socketserver, subprocess, tarfile, threading, time, urllib.request


FACTS = {"orin": True, "module": "Jetson Orin NX 16 GB", "l4t": "36.4.4", "ram": 15.3, "ram_free": 9, "docker": "nvidia", "compose": True, "gpu": True, "disk": 100, "cores": 8, "load": 1, "power": "40W", "temp": 50, "lan": 1000, "net": True, "clock": True, "ports": [], "mic": False, "screen": True, "cameras": 0}


def package(t):
    """The install files of a pretend app "new": its folder, one model in two parts, one image."""
    p = t / "package"; (p / "blobs").mkdir(parents=True); (p / "apps").mkdir()
    def blob(b): d = hashlib.sha256(b).hexdigest(); (p / "blobs" / d).write_bytes(b); return [d, len(b)]
    s = f'#!/bin/sh\ncase $1 in start) touch {t}/run/new-app; echo ok > {t}/web/new; [ -e {t}/part.broken ] || echo ok > {t}/web/new.part;; off) rm -f {t}/run/new-app {t}/web/new {t}/web/new.part;; esac\n'.encode(); f = io.BytesIO(); (t / "new-x").write_bytes(s)
    with tarfile.open(fileobj=f, mode="w") as a: i = tarfile.TarInfo("scripts/x"); i.size, i.mode = len(s), 0o755; a.addfile(i, io.BytesIO(s))
    (p / "apps/new.json").write_text(json.dumps({"version": "1", "code": blob(f.getvalue()), "files": [["models/m", [blob(b"a" * 3_000_000), blob(b"b" * 1000)]]], "images": {"index": [], "manifest": [{"Config": "x", "RepoTags": ["new:1"], "Layers": []}], "blobs": [blob(b"layer" * 900_000)]}}))


def note(f, l):
    with open(f, "a") as o: o.write(f"{l}\n")


def source(t, web):
    """The same app without a folder: a git repository, a model, a ready image and one to build."""
    s = t / "source"; (s / "scripts").mkdir(parents=True); (s / "engine").mkdir(); (s / "engine/Dockerfile").write_text("FROM x\n"); (s / "scripts/x").write_text((t / "new-x").read_text()); (s / "scripts/x").chmod(0o755); m = b"m" * 3_000_000; (t / "web/model.bin").write_bytes(m)
    if not shutil.which("git"): (t / "bin/git").write_text(f'#!/bin/sh\ncase "$3" in checkout) cp -r {s}/. "$2";; esac\n'); (t / "bin/git").chmod(0o755)   # the image of the click test has none
    g = lambda *a: "0" * 40 if (t / "bin/git").exists() else subprocess.run(["git", "-c", "user.name=x", "-c", "user.email=x@example.invalid", *a], cwd=s, check=True, capture_output=True, text=True).stdout.strip(); g("init", "-q"); g("add", "."); g("commit", "-qm", "1")
    return {"code": {"git": f"file://{s}", "commit": g("rev-parse", "HEAD")}, "files": [{"path": "models/m", "url": f"http://127.0.0.1:{web}/model.bin", "size": len(m), "sha256": hashlib.sha256(m).hexdigest()}], "pull": [{"image": "maker.example/base@sha256:" + "0" * 64, "tag": "maker.example/base:1", "size": 1000000}], "build": [{"image": "new-engine:1", "dir": "engine", "sec": 3, "args": {"A": "1"}}], "license": [{"name": "Maker's license", "url": "https://example.invalid/license"}], "disk": 60, "minutes": [45, 120]}


def handler(t):
    """The pretend internet: files from the folder web, also from the middle on. web/model.cut = "3": three times the connection breaks half way. web/model.off: half of it comes, then no more."""
    class H(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *a): super().__init__(*a, directory=str(t / "web"))
        def log_message(self, *a): pass
        def do_POST(self):
            """Two's own lights, and the shared page of another app: it passes the switch on to the Deck, which has the port before this one."""
            b = self.rfile.read(int(self.headers["content-length"]))
            if self.path == "/api/light": j = json.loads(b); note(t / "light.asked", "own"); (t / "leds" / {"box": "sys-led/brightness", "wifi": "wlan-led/link"}[j["which"]]).write_text(f"{int(j['on'])}\n"); [(t / f"leds/wlan-led/{x}").write_text("0\n") for x in ("tx", "rx") if j["which"] == "wifi"]; r = b"{}"
            else: note(t / "light.asked", "forwarded"); r = urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{self.server.server_port - 1}{self.path}", b, {"content-type": "application/json", "x-deck": "1"}), timeout=8).read()
            self.send_response(200); self.send_header("content-length", str(len(r))); self.end_headers(); self.wfile.write(r)
        def do_GET(self):
            f = t / "web" / self.path.strip("/"); r = self.headers.get("Range")
            if not f.name.startswith("model") or not f.is_file(): return super().do_GET()
            b, a = f.read_bytes(), int(r[6:-1]) if r else 0; cut = f.with_suffix(".cut"); note(t / "asked", a); n = int(cut.read_text()) if cut.exists() else 0
            if (off := f.with_suffix(".off").exists()) and r: self.send_response(503); self.send_header("content-length", "0"); self.end_headers(); return
            if off: n = 1
            self.send_response(206 if r else 200); self.send_header("content-length", str(len(b) - a)); self.end_headers(); b = b[a:]
            if n: cut.write_text(str(n - 1)) if n > 1 else cut.unlink(missing_ok=True); self.wfile.write(b[:len(b) // 2]); self.wfile.flush(); self.connection.close(); return
            self.wfile.write(b)
    return H


def docker(t):
    """Docker's own interface, only to load an image. pull.broken: the first time it breaks off."""
    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a): pass
        def address_string(self): return ""
        def do_POST(self):
            note(t / "pulled", self.path)
            if "/tag?" in self.path: self.send_response(201); self.send_header("content-length", "0"); self.end_headers(); return
            self.send_response(200); self.end_headers(); say = lambda **k: (self.wfile.write(json.dumps(k).encode() + b"\n"), self.wfile.flush(), time.sleep(.1))
            for i in range(1, 6):
                say(status="Downloading", id="a", progressDetail={"current": i * 200000, "total": 1000000})
                if i == 3 and (t / "pull.broken").exists(): (t / "pull.broken").unlink(); say(error="connection reset"); return
            say(status="Extracting", id="a", progressDetail={"current": 1, "total": 2}); say(status="Pull complete", id="a", progressDetail={})
    class S(socketserver.ThreadingMixIn, socketserver.UnixStreamServer): daemon_threads = True
    s = S(str(t / "docker.sock"), H); threading.Thread(target=s.serve_forever, daemon=True).start(); return s


def make(t, web=8199):
    t = pathlib.Path(t); (t / "bin").mkdir(parents=True); (t / "run").mkdir(); (t / "web").mkdir(); (t / "web/open").write_text("source")
    def sh(p, s): p.parent.mkdir(parents=True, exist_ok=True); p.write_text("#!/bin/sh\n" + s); p.chmod(0o755)
    sh(t / "bin/docker", f'case "$1" in ps) [ -e {t}/docker.broken ] && exit 1; ls {t}/run;; build) echo "$@" >> {t}/built; [ -e {t}/build.broken ] && {{ echo "#7 1.2 error: no such header"; exit 1; }}; for i in 1 2 3; do echo "#7 1.0 [$i/3] Building CXX x"; sleep ${{SLOW:-1.2}}; done;; system) echo \'{{"Type":"Images","Size":"1.5GB"}}\';; load) [ -e {t}/load.broken ] && {{ echo "no space left"; exit 1; }}; cat > {t}/loaded.tar; sleep ${{SLOW:-1}};; info) [ -e {t}/unlinked ] && echo "{{}}" || echo "{{\"nvidia\":{{}}}}";; image) [ "$3" = -f ] && {{ [ -e {t}/unbuilt ] && {{ echo "Error: No such image: new:1" >&2; exit 1; }}; exit 0; }}; [ "$2" = rm ] && echo "$3" >> {t}/removed; exit 1;; esac; exit 0\n')
    # the password window: pk.mode = closed (126), none (127, no window there) or empty (typed). Never the real one
    (t / "ready").write_text(f'F={t}/facts.json; N={t}/setup-note; for p in 5 40 80; do echo "@ $p Loading Docker" >> $N; sleep ${{SLOW:-.6}}; done; [ -e {t}/setup.broken ] && {{ echo "STOPPED No internet" >> $N; exit 1; }}; sed -i "s/\\"docker\\": \\"\\"/\\"docker\\": \\"nvidia\\"/" $F; echo DONE >> $N\n')
    sh(t / "bin/pkexec", f'echo "$1" >> {t}/pk.log; case "$(cat {t}/pk.mode 2>/dev/null)" in closed) exit 126;; none) exit 127;; esac; sleep 1; exec sh {t}/ready\n')
    for i, n, o in (("one", "One", 1), ("two", "Two", 2)):
        sh(t / i / "scripts/x", f'case $1 in start) [ -e {t}/{i}.broken ] && {{ echo "The model is missing"; exit 1; }}; sleep ${{SLOW:-1}}; touch {t}/run/{i}-app; echo ok > {t}/web/{i};; off) sleep ${{SLOW:-1}}; [ -e {t}/{i}.stuck ] || rm -f {t}/run/{i}-app {t}/web/{i};; esac\n')
        d = t / "apps" / i; d.mkdir(parents=True)
        (d / "a.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 10"><rect width="16" height="10" fill="#357"/></svg>'); (d / "b.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 10"><rect width="16" height="10" fill="#753"/></svg>')
        (d / "app.json").write_text(json.dumps({"order": o, "name": n, "line": f"The {n} app", "about": "For tests <b>only</b>", "features": ["A", "B"], "color": "#234", "port": 9, "dir": str(t / i), "data": {"name": "Recordings", "env": "WHERE", "path": str(t / "video")}, "start": ["scripts/x", "start"], "off": ["scripts/x", "off"], "containers": f"^{i}-",
            "health": f"http://127.0.0.1:{web}/{i}", "busy": [{"url": f"http://127.0.0.1:{web}/{i}.busy", "match": "live", "text": "A meeting is running"}], "off_note": f"{n} stops.", **({"lights": f"http://127.0.0.1:{web}/api/light"} if i == "two" else {}), "needs": {"memory": "13 GB"}, "license": "AGPL-3.0", "source": f"http://127.0.0.1:{web}/{'open' if i == 'one' else 'private'}", "tested": ["This box"], "shots": [{"file": "a.svg", "text": "First"}, {"file": "b.svg", "text": "Second"}]}))
    for i, j in (("three", {"order": 3, "name": "Three", "dir": str(t / "three"), "missing": "Needs an installer", "source": "https://example.invalid"}), ("web", {"order": 4, "name": "Site", "online": "https://example.invalid"})):
        d = t / "apps" / i; d.mkdir(); (d / "app.json").write_text(json.dumps({"line": "x", "about": "x", "features": [], "color": "#345", "license": "x", "tested": [], "shots": []} | j))
    sh(t / "bin/pgrep", f"[ -e {t}/term.on ] && echo 1234\n"); d = t / "apps/term"; d.mkdir()  # installed and run in a terminal
    (d / "app.json").write_text(json.dumps({"order": 6, "name": "Term", "line": "x", "license_text": "Made from a part of others.", "license_links": [{"name": "Notice", "url": "https://github.com/x/y"}], "about": "x", "features": [], "color": "#345", "license": "x", "tested": [], "shots": [], "port": web, "dir": str(t / "term"), "installed": str(t / "term-here"), "process": "^term", "stop": "term stop", "limits": {"ram": 8, "disk": 1, "cam": True}, "source": "https://example.invalid/r", "branch": "main", "readme": "README.md", "before": "Quit One first.",
        "scripts": {"docker": False, "load": "7 GB", "time": "an hour", "before": "Quit One first.", "all": {"title": "Everything with one command", "text": "All", "cmd": "git clone x && ./install.sh"}, "steps": [{"title": "Load <b>it</b>", "text": "From GitHub", "cmd": "git clone x\ncd \"x\""}, {"title": "Run it", "text": "Long", "cmd": "./install.sh"}]},
        "cli": [{"title": "Start", "cmd": "term bg", "text": "y"}, {"title": "Stop", "cmd": "Ctrl+C", "key": True, "text": "z"}]}))
    (d / "README.md").write_text("# Term <img src=x onerror=alert(1)>\n\nSome **bold** text,\ntwo lines, see [more](./MORE.md) and [bad](javascript:alert(1)).\n\n```bash\ngit clone x   # <b>\n```\n\n- one `a*b*c`\n  goes on\n- two\n  - in it\n\n| A | B |\n|---|---|\n| 1 | 2 |\n\n<details><summary>Under <code>it</code></summary>\n\n&lt;ip&gt;\n</details>\n")
    package(t); d = t / "apps/new"; d.mkdir(); (d / "app.json").write_text(json.dumps({"order": 5, "name": "New", "line": "Not here yet", "about": "x", "features": [], "color": "#345", "license": "x", "tested": [], "shots": [], "port": web, "parts": [{"name": "Recorder", "url": f"http://127.0.0.1:{web}/new.part"}], "dir": str(t / "new"), "start": ["scripts/x", "start"], "off": ["scripts/x", "off"], "containers": "^new-", "health": f"http://127.0.0.1:{web}/new", "after": "",
        "needs": {"box": "Jetson Orin", "memory": "16 GB", "storage": "40 GB", "also": "Microphone"}, "limits": {"ram": 16, "disk": 40, "ports": [], "mic": True, "video": True, "net": "It works without"}, "scripts": {"docker": True, "load": "11 GB", "time": "two hours", "images": ["new:1"], "all": {"title": "Everything with one command", "text": "All", "cmd": "get-new", "other": "get-new-github"}, "steps": [{"title": "Get it", "text": "y", "cmd": "a"}, {"title": "Start it", "text": "z", "cmd": "b"}]}, "install": {"files": ["models/m"], "images": ["new:1"], "after": "Wait a little.", "online": source(t, web), "ask": [{"id": "admin", "label": "Name", "value": "admin", "match": "[a-z]{2,9}", "hint": "small letters"}, {"id": "password", "label": "Password", "type": "password", "match": ".{8,99}", "hint": "At least 8"}, {"id": "video", "label": "Video", "type": "disk"}]}}))
    (d / "setup.sh").write_text(f'[ -e {t}/setup.broken ] && {{ echo "no light"; exit 1; }}; echo "@ 50 Half"; sleep ${{SLOW:-1}}; echo "$ASK_ADMIN $ASK_PASSWORD $ASK_VIDEO" > answers\n')
    (t / "facts.json").write_text(json.dumps(FACTS | {"disks": [[str(t / "v1"), "Second disk"], [str(t / "v2"), "System disk"]]}))
    (t / "oc").mkdir(); [(t / f"oc/oc{k}_event_cnt").write_text(f"{n}\n") for k, n in ((1, 0), (2, 0), (3, 50))]
    (t / "apps/bad").mkdir(); (t / "apps/bad/app.json").write_text("{")
    for p, v in (("sys-led/brightness", 1), ("wlan-led/link", 1), ("wlan-led/tx", 1), ("wlan-led/rx", 0)): f = t / "leds" / p; f.parent.mkdir(parents=True, exist_ok=True); f.write_text(f"{v}\n")
    return {"DECK_APPS": str(t / "apps"), "DECK_DATA": str(t / "data"), "DECK_LEDS": str(t / "leds"), "DECK_OC": str(t / "oc"), "DECK_TAILSCALE": "0", "DECK_LAN": "127.0.0.1", "DECK_WAIT": "4", "DECK_STEPS": "[0.2, 1, 2]", "DECK_HEALTH": "0.4", "DECK_LINK": "0.4", "DECK_PAUSE": "[1, 1.5]", "DECK_DOCKER": str(t / "docker.sock"), "DECK_SETUP_NOTE": str(t / "setup-note"), "DECK_PACKAGE": str(t / "package"), "DECK_FACTS": str(t / "facts.json"), "PATH": f"{t}/bin:" + os.environ["PATH"]}
