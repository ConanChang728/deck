# Deck - Copyright (C) 2026 Conan Chang - SPDX-License-Identifier: AGPL-3.0-or-later
"""The deck: one page for the apps of the box. Start one, open it, turn it off and get its memory back.

It runs beside the apps, not in a container, because it calls their own commands (scripts/nvs, scripts/meetbox). Python only, nothing to install.
An app is a folder in apps/ (or apps.local/, not in git) with app.json and pictures. Only commands written there are ever run.
Only one heavy app at a time: the box has 16 GB for everything."""
import ctypes, grp, json, os, pathlib, pwd, re, shlex, socket, subprocess, sys, threading, time, urllib.parse, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
ROOT = pathlib.Path(__file__).resolve().parent; sys.path.insert(0, str(ROOT))
from shared.box import Lights, read
import check, install, online
from shared import device
E = os.environ.get
CONF = json.loads((ROOT / "deck.json").read_text()); PORT = int(E("DECK_PORT", CONF["port"])); ONE = CONF["one_click"] = E("DECK_ONE_CLICK", str(int(CONF.get("one_click", False)))) == "1"  # off: the page shows the commands to install, and installs nothing itself (owner, 12-31)
DATA = pathlib.Path(E("DECK_DATA", ROOT / "data"))
APPS = [pathlib.Path(p) for p in E("DECK_APPS", f"{ROOT}/apps:{ROOT}/apps.local").split(":")]; WAIT = float(E("DECK_WAIT", 240))
TYPES = {".html": "text/html; charset=utf-8", ".svg": "image/svg+xml", ".png": "image/png", ".jpg": "image/jpeg", ".webp": "image/webp"}


def get(url, sec=2, data=None):
    """(status, text), or (0, '') when nobody answers."""
    try:
        r = urllib.request.Request(url, data, {"content-type": "application/json"} if data else {})
        with urllib.request.urlopen(r, timeout=sec) as f: return f.status, f.read(2_000_000).decode(errors="replace")
    except urllib.error.HTTPError as e: return e.code, ""
    except (OSError, ValueError): return 0, ""


def lan():
    """The address of this box for other devices: the one that leads out. Nothing is sent. None without a network."""
    if E("DECK_LAN"): return E("DECK_LAN")  # tests
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s: s.connect(("192.0.2.1", 9)); return s.getsockname()[0]
    except OSError: return None


def answers(ip, port):
    try: socket.create_connection((ip, port), .5).close(); return True
    except OSError: return False


def run(cmd, cwd=None, sec=60):
    """(worked, last line). No screen: an app must not open a window on the box because somebody pressed Start elsewhere."""
    env = {k: v for k, v in os.environ.items() if k not in ("DISPLAY", "WAYLAND_DISPLAY")} | {"GIT_TERMINAL_PROMPT": "0"}
    try: r = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, errors="replace", timeout=sec, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired: return False, "It took too long"
    except OSError as e: return False, e.strerror or "It could not be run"
    out = (r.stdout.strip() or r.stderr.strip()).splitlines(); return r.returncode == 0, out[-1][:300] if out else ""


class App:
    def __init__(self, d):
        self.d, self.j = d, json.loads((d / "app.json").read_text()); self.id = d.name; self.dir = pathlib.Path(os.path.expanduser(self.j["dir"])) if self.j.get("dir") else None
        self.names = re.compile(self.j["containers"]) if self.j.get("containers") else None

        self.cli = bool(self.j.get("cli"))  # installed and run by its owner in a terminal, the way its own README says: the deck shows how, and sees whether it runs

    @property
    def part(self): return self.dir.with_name(self.dir.name + ".part")
    @property
    def installed(self):
        if self.cli: return os.path.isfile(os.path.expanduser(self.j["installed"]))
        if not (self.j.get("start") and self.dir and (self.dir / self.j["start"][0]).is_file()): self.whole = False; return False
        return self.built()
    whole, asked = False, 0
    def built(self):
        """The code is there long before the app can run: the images are built last. Asked only until they are there. No answer from Docker: not our question here."""
        want = self.j.get("scripts", {}).get("images")
        if not want or self.whole: return True
        if time.monotonic() - self.asked < 4: return False
        try: r = subprocess.run(["docker", "image", "inspect", "-f", "x", *want], capture_output=True, text=True, timeout=15); self.whole = r.returncode == 0
        except (OSError, subprocess.TimeoutExpired): return True
        self.asked = time.monotonic(); return self.whole or "no such" not in r.stderr.lower()
    def cmd(self, k): return [str(self.dir / self.j[k][0]), *self.j[k][1:]]
    def busy(self):
        """Why it must not be turned off now, or ''."""
        for b in self.j.get("busy", []):
            if re.search(b["match"], get(b["url"])[1]): return b["text"]
        return ""


class Switch:
    """The lights for the shared page: switched through the app that keeps them too (Deck.light)."""
    def __init__(self, deck): self.show, self.set = deck.lights.show, deck.light


class Deck:
    def __init__(self):
        self.lock, self.job = threading.Lock(), None; self.seen, self.at = [], 0; self.files, self.work_on = install.Files(DATA), None
        self.apps = {}
        for r in APPS:
            for d in sorted(r.glob("*/app.json")):
                try: a = App(d.parent); self.apps[a.id] = a
                except (ValueError, KeyError, re.error) as e: print(f"app {d.parent.name} left out: {e}", flush=True)
        self.order = sorted(self.apps.values(), key=lambda a: (a.j.get("order", 99), a.id)); self.dev = device.Device(DATA, lambda: [a.j["name"] for a in self.order if self.state(a) == "running"], self.parts, None, json.loads(E("DECK_STEPS", "[]")), lambda: self.summary()["text"], [*device.WATCH[:2], "System disk almost full, or a disk missing", *device.WATCH[3:], "Docker does not answer", "An app or a part of it does not work", "MeetBox runs without a USB microphone"])
        self.sensors, self.lights, self.usage = self.dev.sensors, self.dev.lights, self.dev.usage; self.dev.lights = Switch(self); self.docker, self.open, self.update = True, {}, {"newer": False, "busy": False, "error": ""}; self.build = run(["git", "-C", str(ROOT), "rev-parse", "--short", "HEAD"])[1] if (ROOT / ".git").exists() else ""

    # ---- what runs
    def containers(self, new=False):
        if new or time.monotonic() - self.at > 2:
            try: r = subprocess.run(["docker", "ps", "--format", "{{.Names}}"], capture_output=True, text=True, timeout=15); self.docker = r.returncode == 0; self.seen = r.stdout.split() if self.docker else self.seen
            except (OSError, subprocess.TimeoutExpired): self.docker = False
            self.docker = self.docker or not any(a.installed and a.j.get("containers") for a in self.order)  # a new device: no app needs it yet, so nothing is wrong
            self.at = time.monotonic()
        return self.seen

    def up(self, a, new=False):
        if a.cli: return bool(check.out("pgrep", "-f", a.j["process"], sec=5))
        return bool(a.names and any(a.names.search(n) for n in self.containers(new)))
    def ready(self, a):
        if a.cli: return answers("127.0.0.1", a.j["port"])
        return 200 <= get(a.j["health"])[0] < 400 if a.j.get("health") else True
    def bad(self, a):
        """The main parts that do not work, by name. The page of an app can open while its recorder is down (found in the review, 12-30)."""
        return [p["name"] for p in a.j.get("parts", []) if not 200 <= get(p["url"])[0] < 400]
    def reach(self, a):
        """Its address for other devices, '' when it opens only on this box, None when that is not known."""
        ip = lan(); s = a.j.get("scheme", "http"); p = a.j["port"]
        return None if not ip else f"{s}://{ip}{'' if p == 80 else f':{p}'}/" if answers(ip, p) else ""
    def state(self, a):
        if a.j.get("online"): return "online"
        j = self.job
        if j and not j["done"] and j["now"] == a.id: return j["doing"]
        if self.up(a): return "running" if self.ready(a) else "starting"
        return "off" if a.installed else "missing"

    def show(self):
        apps = []
        for a in self.order:
            j = {k: v for k, v in a.j.items() if k not in ("start", "off", "containers", "busy", "health", "dir", "limits", "install", "parts", "installed", "process", "data")}; s = self.state(a); apps.append(j | ({"bad": self.bad(a), "lan": self.reach(a)} if s == "running" else {}) | {"id": a.id, "state": s, "open": self.open.get(a.id, False), "can_install": bool(a.j.get("install") or a.j.get("scripts")), "begun": ONE and bool(a.j.get("install")) and s == "missing" and a.part.is_dir()})
        return {"deck": CONF, "apps": apps, "job": self.job, **{k: v for k, v in self.dev.state().items() if k != "running"}, "update": self.update, "build": self.build}

    def summary(self):
        """What this device is and can do, in sentences. Read again each time, the search for cameras once a minute."""
        return check.tell([(a.id, a.j["name"], a.j["limits"], a.installed, a.cli) for a in self.order if a.j.get("limits")], check.base(), "Install" if ONE else "The install script")

    def health(self):
        """Looks every 10 seconds. A fault counts when it is there twice in a row: an app that starts, or one slow answer, is no problem."""
        last, since, asked, linked = [], {}, -1e9, True
        while True:
            try:
                j = self.job; busy = j and not j["done"]; run = [a for a in self.order if not a.j.get("online") and self.up(a) and not (busy and j["now"] == a.id)]; self.usage.peaks.apps = [a.j["name"] for a in run]; m = self.usage.sum(60, ("mem", "temp")) | {"peaks": self.usage.peaks.recent(600)}; t = time.monotonic(); since = {a.id: since.get(a.id, t) for a in run}; old = [a for a in run if t - since[a.id] >= WAIT]  # the first minutes belong to starting
                if self.docker and t - asked > float(E("DECK_LINK", 60)): asked = t; r = subprocess.run(["docker", "info", "--format", "{{json .Runtimes}}"], capture_output=True, text=True, timeout=15); linked = r.returncode != 0 or "nvidia" in r.stdout
                now = check.trouble({"docker": self.docker, "unlinked": [] if linked or not self.docker else [a.j["name"] for a in self.order if a.names and a.installed], "bad": [(a.j["name"], b) for a in old if self.ready(a) and (b := self.bad(a))] + [(a.j["name"], ["its page"]) for a in old if not self.ready(a)], "no_mic": [a.j["name"] for a in run if a.j.get("limits", {}).get("mic")] if not check.mic() else [],
                                     "lost": check.lost(), **{k: v for k, v in self.sensors.read().items() if k.startswith("disk_")}, **m})
                kind = lambda s: re.sub(r"[\d.]+", "", s); was = {kind(s) for s in last}; self.dev.see([s for s in now if kind(s) in was]); last = now
            except Exception as e: print("health:", type(e).__name__, e, flush=True)
            time.sleep(float(E("DECK_HEALTH", 10)))

    def public(self):
        """Whose source everybody can open: asked every hour as a stranger, without a sign-in. A private one gets no link (found by Verify, 12-31). No answer: as before."""
        while True:
            n = {a.id: get(a.j["source"], 8)[0] for a in self.order if a.j.get("source")}; self.open |= {i: c == 200 for i, c in n.items() if c}; time.sleep(3600 if all(n.values()) else 60)

    def newer(self):
        """Is a newer deck on GitHub? Asked every hour. Only for ~/deck, and never where it holds work of its own: scripts/get would refuse there too."""
        g = lambda *a: run(["git", "-C", str(ROOT), *a], sec=60); home = pathlib.Path(E("DECK_HOME", pathlib.Path.home() / "deck")).resolve() == ROOT
        while home:
            if not (ROOT / ".git").exists(): new = check.online("https://github.com")   # it came with the install files
            else:
                own = g("status", "--porcelain")[1] or not g("merge-base", "--is-ancestor", "HEAD", "refs/remotes/origin/main")[0]
                new = not own and (at := g("ls-remote", "origin", "refs/heads/main"))[0] and bool(at[1]) and at[1].split()[0] != g("rev-parse", "HEAD")[1]
            self.update = self.update | {"newer": bool(new)}; time.sleep(3600)

    def renew(self):
        """scripts/get brings the new one and starts it; this one ends then. Apps go on."""
        with self.lock:
            if not self.update["newer"] or self.update["busy"]: return 409, {"error": "There is nothing to update"}
            if self.job and not self.job["done"]: return 409, {"error": f"Wait: {self.job['text']}"}
            self.update = self.update | {"busy": True, "error": ""}
        def go():
            try: r = subprocess.run([E("DECK_GET", str(ROOT / "scripts/get"))], stdin=subprocess.DEVNULL, capture_output=True, text=True, start_new_session=True, timeout=600); l = (r.stdout + r.stderr).strip().splitlines(); bad = "" if not r.returncode else re.sub(r"^STOPPED, nothing was changed: ", "", next((x for x in l if x.startswith("STOPPED")), l[-1] if l else ""))[:300] or "It did not work"
            except (OSError, subprocess.TimeoutExpired) as e: bad = "GitHub does not answer"
            self.update = self.update | {"busy": False, "error": bad}
        threading.Thread(target=go, daemon=True).start(); return 200, {"ok": True}

    def parts(self):
        """The folders that fill the disks, for device.Disks: of each app its own folder and what it records, and the install files."""
        l = []
        for a in self.order:
            if not a.dir or not a.dir.is_dir(): continue
            l.append((f"{a.j['name']}: models and settings", [str(a.dir)], ""))
            if d := a.j.get("data"):
                m = re.search(rf"^{re.escape(d['env'])}=(.+)$", read(a.dir / ".env") or "", re.M); p = os.path.realpath(os.path.expanduser(m[1].strip().strip("\"'") if m else d["path"]))
                if not p.startswith(str(a.dir.resolve()) + "/"): l.append((f"{a.j['name']}: {d['name'].lower()}", [p], d.get("note", "")))
        return l + [("Install files", [str(p) for p in sorted(pathlib.Path.home().glob("deck-package*"))], "")]

    # ---- start and turn off
    def ask(self, i, action, switch):
        """(status, answer). 409 with 'other': the page asks before it turns that one off."""
        a = self.apps.get(i)
        if not a or not a.installed: return 404, {"error": "This app is not installed"}
        if a.cli: return 409, {"error": f"{a.j['name']} is started and stopped in a terminal. Its page shows how"}
        with self.lock:
            if self.job and not self.job["done"]: return 409, {"error": f"Wait: {self.job['text']}"}
            others = [o for o in self.order if o is not a and o.installed and self.up(o, True)] if action == "start" else []
            if action == "start" and self.up(a, True) and self.ready(a): return 409, {"error": f"{a.j['name']} is already running"}
            for o in others if action == "start" else [a]:
                if o.cli: return 409, {"error": f"{o.j['name']} is running. Stop it first in a terminal: {o.j['stop']}"}
                if why := o.busy(): return 409, {"error": f"{o.j['name']} was not closed. {why}"}
            if others and not switch: return 409, {"other": [o.j["name"] for o in others], "note": " ".join(o.j.get("off_note", "") for o in others).strip()}
            self.job = {"app": a.id, "action": action, "now": a.id, "doing": "starting", "text": "", "t0": time.time(), "done": False, "ok": None, "freed": None}
        threading.Thread(target=self.work, args=(a, action, others), daemon=True).start(); return 200, {"ok": True}

    # ---- install: check the box, copy, set up, start
    def check(self, i):
        a = self.apps.get(i)
        if not a or not (a.j.get("install") or a.j.get("scripts")): return 404, {"error": "This app cannot be installed from here"}
        if a.installed: return 409, {"error": f"{a.j['name']} is already installed"}
        if not (ONE and a.j.get("install")):
            s = a.j.get("scripts") or {}; lim = a.j["limits"]; r = check.judge(a.j["name"], lim, check.look(lim.get("ports", []), bool(s.get("docker"))) | {"peaks": self.usage.peaks.recent(86400)}, 0, [o.j["name"] for o in self.order if o is not a and o.installed and self.up(o)], script=s)
            if a.part.is_dir(): r["more"].append(["warn", "Old files", f"An install that was broken off left the folder {a.part}. Nothing uses it, you can delete it"])
            return 200, r | {"setup": False, "ask": [], "scripts": True}
        lim = a.j["limits"]; gb = self.files.size(i) / 1e9; net = None if gb else a.j["install"].get("online"); f = check.look(lim.get("ports", []), bool(net)) | {"peaks": self.usage.peaks.recent(86400)}; r = check.judge(a.j["name"], lim, f, gb, [o.j["name"] for o in self.order if o is not a and o.installed and self.up(o)], net, a.part.is_dir())
        r["setup"] = any(x[0] == "do" for x in r["must"]); r["ask"] = [q | ({"options": f["disks"]} if q.get("type") == "disk" else {}) for q in a.j["install"].get("ask", [])]
        if net and net.get("license"): r["ask"].append({"id": "license", "type": "accept", "label": "I accept these licenses", "links": net["license"], "match": "yes", "hint": "needed to load these parts"})
        return 200, r

    def put(self, i, answers):
        """Install app i. The box is checked once more: what the page shows may be old."""
        if not ONE: return 404, {"error": "This Deck shows how to install an app, it does not do it itself"}
        c, r = self.check(i)
        if c != 200: return c, r
        if not r["ok"]: return 409, {"error": "This device did not pass the check. " + next(x[2] for x in r["must"] if x[0] == "no")}
        good = {}
        for q in r["ask"]:
            v = answers.get(q["id"]) if isinstance(answers, dict) else None
            if not isinstance(v, str) or (v not in [o[0] for o in q["options"]] if "options" in q else not re.fullmatch(q["match"], v) or "\n" in v): return 400, {"error": f"{q['label']}: {q.get('hint', 'choose one')}"}
            good[q["id"]] = v
        a = self.apps[i]
        with self.lock:
            if self.job and not self.job["done"]: return 409, {"error": f"Wait: {self.job['text']}"}
            self.job = {"app": i, "action": "install", "now": i, "doing": "installing", "text": f"Installing {a.j['name']}", "t0": time.time(), "done": False, "ok": None, "freed": None, "pct": 0, "step": 0, "steps": [], "detail": "", "left": None}
            w = self.work_on = self.maker(a, good, r["setup"]); self.say(steps=[*["Get the device ready"] * r["setup"], *w.STEPS])
        threading.Thread(target=self.installing, args=(a, self.work_on), daemon=True).start(); return 200, {"ok": True}

    def maker(self, a, answers, setup=False):
        """From the folder deck-package when it is there, else from the internet."""
        x = (self.files, a.id, a.dir, a.d / "setup.sh", answers, self.say, setup); return install.Install(*x) if self.files.app(a.id) else online.Online(a.j["install"]["online"], *x)

    def installing(self, a, w):
        n = a.j["name"]; after = a.j["install"].get("after", "")
        try:
            if w.device: w.ready(); again({"app": a.id, "answers": w.answers, "job": self.job})
            w.run(); others = [o.j["name"] for o in self.order if o is not a and o.installed and self.up(o, True)]
            if others: self.say(ok=True, pct=100, text=f"{n} is installed. Quit {' and '.join(others)}, then press Start")
            else:
                self.start(a, "installing"); ok = self.job["ok"]
                if ok: self.say(pct=100, text=f"{n} is installed and ready", after=after)
                elif self.job.get("bad"): self.say(text=f"{n} is installed, but not all of it works yet")
        except install.Stopped: w.clean(); self.say(ok=False, stopped=True, text=f"{n} was not installed. Everything that was copied is removed")
        except install.Fault as e: self.say(ok=False, text=f"{n} was not installed. {e}")
        except OSError as e: self.say(ok=False, text=f"{n} was not installed. " + ("The disk is full" if e.errno == 28 else e.strerror or "A file could not be read or written"))
        except Exception as e: print("install:", type(e).__name__, e, flush=True); self.say(ok=False, text=f"{n} was not installed. Look at the log of the deck")
        finally: self.work_on = None; w.answers = {}; self.containers(True); self.say(done=True, end=time.time())

    def go_on(self, r):
        """After again(): the same install, now with the right to use Docker."""
        a = self.apps[r["app"]]; self.job = r["job"]; w = self.work_on = self.maker(a, r["answers"]); w.pre = 1; threading.Thread(target=self.installing, args=(a, w), daemon=True).start()

    def stop(self, i):
        w = self.work_on
        if not w or w.id != i or w.step >= len(w.STEPS) - 1 or w.device and w.fixed: return 409, {"error": "It cannot be stopped now"}
        w.cancel(); self.say(text="Stopping, and cleaning up"); return 200, {"ok": True}

    def password(self, i):
        """Ask Again: the window of the device was closed."""
        w = self.work_on
        if not w or w.id != i or not w.device or w.fixed: return 409, {"error": "It does not wait for the password"}
        w.again.set(); return 200, {"ok": True}

    def say(self, **k): self.job = self.job | k
    def work(self, a, action, others):
        try:
            for o in others if action == "start" else [a]:
                if not self.off(o): return
            if action == "start": self.start(a)
        except Exception as e: print("job:", type(e).__name__, e, flush=True); self.say(ok=False, text="Something went wrong. Look at the log of the deck")
        finally: self.containers(True); self.say(done=True, end=time.time())

    def off(self, a):
        n = a.j["name"]; self.say(now=a.id, doing="stopping", text=f"Quitting {n}"); m = self.sensors.read()["mem_used"]; ok, last = run(a.cmd("off"), a.dir, 300)
        if not ok or self.up(a, True): self.say(ok=False, text=f"{n} was not closed. {last}"); return False
        freed = round(m - self.sensors.read()["mem_used"], 1); self.say(ok=True, freed=freed, text=f"{n} is closed. " + (f"{freed} GB of memory is free again" if freed >= .1 else "Its memory is free")); return True

    def start(self, a, doing="starting"):
        n = a.j["name"]; self.say(now=a.id, doing=doing, ok=None, text=f"Starting {n}"); was = self.lights.show(); ok, last = run(a.cmd("start"), a.dir, 600)
        if not ok: self.say(ok=False, text=f"{n} did not start. {last}"); return
        end = time.monotonic() + WAIT * (4 if doing == "installing" else 1)   # the first start may build things for minutes
        while not (page := self.ready(a)) or (bad := self.bad(a)):
            if page: self.say(detail=f"The page opens. Waiting for: {', '.join(bad)}")
            if time.monotonic() > end:
                self.say(ok=False, bad=bad if page else [], text=f"{n} opens, but this does not work yet: {', '.join(bad)}" if page else f"{n} was started, but its page does not answer yet"); return
            time.sleep(1)
        for k, v in was.items():  # an app that keeps its own choice for the lights must not change them
            if v is not None and self.lights.on(k) != v: self.light(k, v)
        self.say(ok=True, text=f"{n} is ready")

    # ---- lights: through the app when it has them too, so that both agree
    def light(self, k, on):
        for a in self.order:
            if a.j.get("lights") and self.up(a) and get(a.j["lights"], 5, json.dumps({"which": k, "on": on}).encode())[0] == 200 and self.lights.on(k) == on: break
        else:
            if not self.lights.set(k, on): return False
        self.keep(); return True

    def keep(self):
        v = {k: x for k, x in self.lights.show().items() if x is not None}; f = DATA / "lights.json"
        if v and read(f) != json.dumps(v): t = f.with_suffix(".new"); t.write_text(json.dumps(v)); t.replace(f)

    def watch(self):
        """After a restart of the box its lights are on: put them as they were. Then remember them once a minute."""
        try: was = json.loads(read(DATA / "lights.json") or "{}")
        except ValueError: was = {}
        if float((read("/proc/uptime") or "1e9").split()[0]) < 600:
            for s in (0, 20, 45):
                time.sleep(s)
                for k in ("box", "wifi"):
                    if was.get(k) is False and self.lights.on(k): self.lights.set(k, False)
        while True:
            try: self.keep()
            except OSError: pass
            time.sleep(60)

    # ---- the projects: git and what they share
    def projects(self, online=False):
        out, S = [], json.loads((ROOT / "shared/shared.json").read_text()); P = [a for a in self.order if a.dir and a.dir.is_dir()]; Q = [a for a in P if not a.cli]
        def one(d, name):
            g = lambda *c, sec=20: subprocess.run(["git", "-C", str(d), *c], capture_output=True, text=True, timeout=sec, env=os.environ | {"GIT_TERMINAL_PROMPT": "0"})
            r = {"name": name, "commit": g("log", "-1", "--format=%cd, %s", "--date=format:%Y-%m-%d").stdout.strip()[:140], "changes": len(g("status", "--porcelain", "-uno").stdout.splitlines()), "license": (d / "LICENSE").is_file()}
            r["checked"] = not online or g("fetch", "-q", sec=60).returncode == 0; n = g("rev-list", "--left-right", "--count", "HEAD...@{u}"); r["ahead"], r["behind"] = map(int, n.stdout.split()) if n.returncode == 0 else (None, None); return r
        for d, n in [(a.dir, a.j["name"]) for a in P] + [(ROOT, CONF["name"])]:
            try: out.append(one(d, n))
            except (OSError, subprocess.TimeoutExpired, ValueError): out.append({"name": n, "commit": "", "changes": 0, "license": False, "checked": False, "ahead": None, "behind": None})
        def has(a, f):
            if a.id in f.get("not_for", {}): return {"s": "no need", "why": f["not_for"][a.id]}
            p = f["find"].get(a.id)
            return {"s": "yes" if p and any(re.search(x[1], read(a.dir / x[0]) or "") for x in p) else "missing", "why": f.get("todo", {}).get(a.id, "")}
        def own(f): return {"s": "no need", "why": ""} if "deck" not in f["find"] else {"s": "yes" if any(re.search(x[1], read(ROOT / x[0]) or "") for x in f["find"]["deck"]) else "missing", "why": ""}  # the Deck itself: only what it should have too
        return {"projects": out, "apps": [a.j["name"] for a in Q] + [CONF["name"]], "shared": [{"name": f["name"], "text": f["text"], "in": [has(a, f) for a in Q] + [own(f)]} for f in S]}


deck: Deck = None
class Page(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"; server_version = "deck"; sys_version = ""; timeout = 60
    def log_message(self, *a): pass
    def send(self, code, body, kind="application/json", keep=False):
        b = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode(); self.send_response(code)
        for k, v in (("content-type", kind), ("content-length", len(b)), ("cache-control", "max-age=300" if keep else "no-store"), ("x-content-type-options", "nosniff"), ("x-frame-options", "DENY"), ("referrer-policy", "no-referrer"), ("x-deck", "1")): self.send_header(k, str(v))
        self.end_headers(); self.wfile.write(b) if self.command != "HEAD" else None

    def known(self):
        """Only by the addresses the deck listens on: else another web page could reach it through a made-up name."""
        return (self.headers.get("host") or "").rsplit(":", 1)[0] in {"localhost", *LISTEN}

    def do_GET(self):
        if not self.known(): return self.send(403, {"error": "Unknown address"})
        p = self.path.split("?")[0]
        if p in ("/", "/index.html"): return self.send(200, (ROOT / "static/index.html").read_bytes(), TYPES[".html"])
        if p in ("/logo.svg", "/icon.svg"): return self.send(200, (ROOT / f"static{p}").read_bytes(), TYPES[".svg"], True)
        if p in ("/license", "/readme"): return self.send(200, (ROOT / ("LICENSE" if p == "/license" else "README.md")).read_bytes(), "text/plain; charset=utf-8", True)
        if p == "/api/state": return self.send(200, deck.show())
        if p == "/api/summary": return self.send(200, deck.summary())
        if p == "/shared/device-page.js": return self.send(200, (ROOT / "shared/device-page.js").read_bytes(), "text/javascript; charset=utf-8")
        if m := re.fullmatch(r"/shared/device/([a-z]+)", p): return self.send(*deck.dev.answer(m[1], self.path.partition("?")[2]))
        if p == "/api/projects" and CONF.get("projects"): return self.send(200, deck.projects())
        if m := re.fullmatch(r"/api/check/([\w-]+)", p): return self.send(*deck.check(m[1]))
        if (m := re.fullmatch(r"/readme/([\w-]+)", p)) and (a := deck.apps.get(m[1])) and a.j.get("readme"): return self.send(200, (a.d / "README.md").read_bytes(), "text/plain; charset=utf-8")
        m = re.fullmatch(r"/shot/([\w-]+)/([\w-]+\.(?:png|jpg|webp|svg))", p); a = deck.apps.get(m[1]) if m else None
        if a and (a.d / m[2]).is_file() and m[2] in [s["file"] for s in a.j.get("shots", [])] + [a.j.get("icon")]: return self.send(200, (a.d / m[2]).read_bytes(), TYPES[pathlib.Path(m[2]).suffix], True)
        self.send(404, {"error": "Not found"})
    do_HEAD = do_GET

    def do_POST(self):
        try: n = int(self.headers.get("content-length") or 0)
        except ValueError: n = -1
        if not 0 <= n < 5000: self.close_connection = True; return self.send(413, {"error": "Too long"})
        raw = self.rfile.read(n); o = self.headers.get("origin")
        if not self.known() or self.headers.get("x-deck") != "1" or (o and o.split("//")[-1] != self.headers.get("host")): return self.send(403, {"error": "Only from the page of the deck"})
        try: b = json.loads(raw or b"{}"); assert isinstance(b, dict)
        except (ValueError, AssertionError): return self.send(400, {"error": "Not understood"})
        m = re.fullmatch(r"/api/apps/([\w-]+)/(start|off)", self.path)
        if m: return self.send(*deck.ask(m[1], m[2], b.get("switch") is True))
        m = re.fullmatch(r"/api/apps/([\w-]+)/(install|stop|password)", self.path)
        if m: return self.send(*(deck.put(m[1], b.get("answers")) if m[2] == "install" else deck.stop(m[1]) if m[2] == "stop" else deck.password(m[1])))
        if self.path == "/shared/device/light": return self.send(*deck.dev.light(b))
        if self.path == "/api/update": return self.send(*deck.renew())
        if self.path == "/api/projects" and CONF.get("projects"): return self.send(200, deck.projects(True))
        self.send(404, {"error": "Not found"})


LISTEN = {"127.0.0.1"}
def listen(ip):
    s = ThreadingHTTPServer((ip, PORT), Page); s.daemon_threads = True; LISTEN.add(ip); threading.Thread(target=s.serve_forever, daemon=True).start(); print(f"http://{ip}:{PORT}", flush=True)


def again(job=None):
    """This program began before its user got the right to use Docker (group docker). Then it starts itself again with it, by sg, and takes a running install along, in memory only."""
    try: g = grp.getgrnam("docker")
    except KeyError: return
    if g.gr_gid in os.getgroups() + [os.getgid()] or pwd.getpwuid(os.getuid()).pw_name not in g.gr_mem or E("DECK_AGAIN") or os.getuid() == 0: return
    env = os.environ | {"DECK_AGAIN": "1"}
    if job: f = os.memfd_create("deck", 0); os.write(f, json.dumps(job).encode()); os.lseek(f, 0, 0); os.set_inheritable(f, True); env["DECK_JOB"] = str(f)
    print("starting again, with Docker", flush=True); os.execve("/usr/bin/sg", ["sg", "docker", "-c", "exec " + shlex.join([sys.executable, "-u", str(ROOT / "server.py")])], env)


def main():
    global deck
    if read(f"/proc/{os.getppid()}/comm") in ("sg", "newgrp"): ctypes.CDLL(None).prctl(1, 15)   # sg waits beside it: when systemd ends that one, this one must end too
    again(); job = os.environ.pop("DECK_JOB", None); deck = Deck()
    if job:
        with open(int(job)) as f: deck.go_on(json.load(f))
    listen("127.0.0.1"); threading.Thread(target=deck.watch, daemon=True).start(); threading.Thread(target=deck.usage.run, daemon=True).start(); threading.Thread(target=deck.summary, daemon=True).start(); threading.Thread(target=deck.health, daemon=True).start(); threading.Thread(target=deck.public, daemon=True).start(); threading.Thread(target=deck.newer, daemon=True).start()
    while True:  # the owner's own Tailscale devices; that address may come later than the deck
        if E("DECK_TAILSCALE", "1") == "1" and len(LISTEN) == 1:
            ok, ip = run(["tailscale", "ip", "-4"], sec=10)
            if ok and re.fullmatch(r"100(\.\d{1,3}){3}", ip):
                try: listen(ip)
                except OSError: pass
        time.sleep(30)
        if not (deck.job and not deck.job["done"]): again()   # an install script in a terminal gave this user the right to use Docker: without this the Deck would see it only after a restart


if __name__ == "__main__": main()
