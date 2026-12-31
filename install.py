# Deck - Copyright (C) 2026 Conan Chang - SPDX-License-Identifier: AGPL-3.0-or-later
"""Puts an app on the box from the install files (made by scripts/make-package): copy it, load its images, run apps/<app>/setup.sh.
Nothing is downloaded. Every file is checked while it is read. How far it is comes from the bytes read and the space filled."""
import glob, hashlib, io, json, os, pathlib, re, shutil, subprocess, tarfile, threading, time


class Stopped(Exception): pass
class Fault(Exception): pass


class Files:
    """The folder with the install files: in the home folder or on a USB stick, or where install.sh wrote it down (data/package). The newest that is complete."""
    def __init__(self, data):
        self.note, self.dir = pathlib.Path(data) / "package", pathlib.Path("/nowhere")
    def dirs(self):
        if d := os.environ.get("DECK_PACKAGE"): return [pathlib.Path(d)]
        l = [pathlib.Path(x) for g in ("~/deck-package*", "/media/*/*", "/media/*/*/deck-package*", "/mnt/deck-package*", "/mnt/*/deck-package*") for x in glob.glob(os.path.expanduser(g))]
        try: l.append(pathlib.Path(self.note.read_text().strip()))
        except OSError: pass
        def age(d):
            try: return (d / "deck.tar").stat().st_mtime
            except OSError: return 0
        return sorted({d for d in l if os.path.isdir(d / "apps") and os.path.isdir(d / "blobs")}, key=age, reverse=True)   # os.path: a folder of another user is no fault
    def app(self, i):
        """What the app consists of, or None when a file is missing or has the wrong size."""
        for d in self.dirs():
            try:
                p = json.loads((d / "apps" / f"{i}.json").read_text())
                if all((d / "blobs" / b).stat().st_size == n for b, n in self.blobs(p)): self.dir = d; return p
            except (OSError, ValueError, KeyError): pass
    def small(self):
        """The one small image that switches the lights; a Deck from GitHub does not have it yet."""
        try: return json.loads((self.dir / "apps/deck.json").read_text())["images"]
        except (OSError, ValueError, KeyError): return None
    @staticmethod
    def blobs(p): return [p["code"], *(x for f in p["files"] for x in f[1]), *p["images"]["blobs"]]
    def size(self, i): p = self.app(i); return sum(dict(map(tuple, self.blobs(p))).values()) if p else 0


class Blob:
    """Reads one file, counts it, and says when it is damaged."""
    def __init__(self, job, d): self.job, self.d, self.h, self.f = job, d, hashlib.sha256(), open(job.files.dir / "blobs" / d, "rb")
    def read(self, n=-1):
        if self.job.stop.is_set(): raise Stopped
        c = self.f.read(n if n >= 0 else 1 << 20)
        self.h.update(c); self.job.count(len(c)); return c
    def end(self):
        self.f.close()
        if self.h.hexdigest() != self.d: raise Fault("An install file is damaged. Copy the folder deck-package again")


class Install:
    STEPS = ["Copy the app", "Load the software", "Set it up", "Start and test"]
    def __init__(self, files, app_id, folder, setup, answers, show, device=False):
        self.files, self.id, self.dir, self.setup, self.answers, self.show, self.stop = files, app_id, pathlib.Path(folder), setup, answers, show, threading.Event()
        self.part = self.dir.with_name(self.dir.name + ".part"); self.t0 = time.monotonic(); self.step, self.got, self.all, self.pct, self.proc, self.new, self.text = 0, 0, 1, 0, None, [], ""; self.device, self.fixed, self.pre, self.again = device, False, int(device), threading.Event()   # device: Docker and the NVIDIA parts are missing

    # ---- how far
    def begin(self, k, total, text=""): self.step, self.got, self.all, self.text = k, 0, max(total, 1), text; self.tell()
    def count(self, n): self.got += n; self.tell()
    def tell(self, force=False):
        p = sum(self.weight[:self.step]) + self.weight[self.step] * min(1, self.got / self.all); new = max(self.pct, min(99, int(100 * p / sum(self.weight))))
        if new == self.pct and time.monotonic() - getattr(self, "at", 0) < 1 and not force: return
        self.pct, self.at = new, time.monotonic(); spent = self.at - self.t0
        self.show(pct=round(20 + new * .8) if self.pre else new, step=self.step + self.pre, steps=[*["Get the device ready"] * self.pre, *self.STEPS], detail=self.text or f"{self.got / 1e9:.1f} of {self.all / 1e9:.1f} GB", left=round(spent * (100 - new) / new / 60) if new >= 5 and spent > 20 else None)

    # ---- the steps
    def ready(self):
        """Docker and the NVIDIA parts, by scripts/setup-device. It needs the password of the device: the device asks for it itself, in a window on its screen, or the owner runs the
        command in a terminal. The Deck never sees it. Either way the script writes how far it is, and this goes on when it is done."""
        note = pathlib.Path(os.environ.get("DECK_SETUP_NOTE", "/run/deck-setup")); s = pathlib.Path(__file__).resolve().parent / "scripts/setup-device"; home = str(pathlib.Path.home())
        age = lambda: note.stat().st_mtime_ns if note.exists() else 0
        was, cmd = age(), "sudo " + (("~" + str(s)[len(home):]) if str(s).startswith(home + "/") else str(s)) + (" build" if type(self) is not Install else ""); steps = ["Get the device ready", *self.STEPS]; args = ["build"] * (type(self) is not Install)
        show = lambda pct, text, ask=None: self.show(pct=pct, step=0, steps=steps, detail=text, left=None, ask=ask, fixed=self.fixed)
        def window():
            try: return subprocess.Popen(["pkexec", str(s), *args], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True), "open"
            except OSError: return None, "none"
        p, w = window()
        while True:
            if self.again.is_set():
                self.again.clear()
                if w != "open": p, w = window()
            if self.stop.is_set() and not self.fixed:
                if p and p.poll() is None: p.terminate()
                raise Stopped
            l = note.read_text(errors="replace").splitlines() if age() != was else []
            if l:
                self.fixed = True
                if l[-1] == "DONE": break
                if l[-1].startswith("STOPPED"): raise Fault(l[-1][8:])
                if m := re.match(r"@ (\d+) (.*)", l[-1]): show(int(m[1]) // 5, m[2])
            else:
                if p and p.poll() is not None: w = "closed" if p.returncode == 126 else "none"
                show(0, "Waiting for the password of the device", {"cmd": cmd, "window": w})
            time.sleep(.5)
        self.device = False; show(20, "Ready")

    def run(self):
        if self.device: self.ready()
        p = self.files.app(self.id)
        if not p: raise Fault("The install files were not found. Plug in the USB stick, or copy the folder deck-package again")
        if (x := self.files.small()) and subprocess.run(["docker", "image", "inspect", "alpine:latest"], capture_output=True).returncode and all((self.files.dir / "blobs" / d).is_file() for d, _ in x["blobs"]):
            i = p["images"]; p["images"] = {"index": i["index"] + x["index"], "manifest": i["manifest"] + x["manifest"], "blobs": sorted({d: n for d, n in [*map(tuple, i["blobs"]), *map(tuple, x["blobs"])]}.items())}
        if self.dir.exists(): raise Fault(f"The folder {self.dir} is there already. Rename it or move it away first")
        f, i = p["code"][1] + sum(n for x in p["files"] for _, n in x[1]), sum(n for _, n in p["images"]["blobs"]); more = p.get("unpack") or int(i * 1.7)
        self.weight = [f, i + more, (f + i + more) * p.get("setup", .05), (f + i + more) * .05]
        self.begin(0, f); self.part.mkdir(parents=True, exist_ok=True); self.copy(p)
        self.begin(1, i + more); self.load(p["images"], i, more)
        self.begin(2, 100, "Making the settings"); self.part.rename(self.dir)
        try: self.first()
        except BaseException: self.dir.rename(self.part); raise
        self.begin(3, 100, "Starting"); self.tell(True)

    def copy(self, p):
        b = Blob(self, p["code"][0]); raw = b""
        while c := b.read(): raw += c
        b.end(); tarfile.open(fileobj=io.BytesIO(raw)).extractall(self.part)
        for name, parts in p["files"]:
            to, tmp = self.part / name, self.part / (name + ".part"); size = sum(n for _, n in parts); to.parent.mkdir(parents=True, exist_ok=True)
            if to.is_file() and to.stat().st_size == size: self.count(size); continue   # from a run before: it got its name only after the check
            with open(tmp, "wb") as t:
                for d, _ in parts:
                    b = Blob(self, d)
                    while c := b.read(): t.write(c)
                    b.end()
            tmp.replace(to)

    def load(self, im, size, more):
        """One stream into docker load. docker then unpacks for minutes without a word: the space it fills tells how far."""
        used = lambda: shutil.disk_usage("/var/lib").used; tags = [t for m in im["manifest"] for t in m.get("RepoTags") or []]
        self.new = [t for t in tags if subprocess.run(["docker", "image", "inspect", t], capture_output=True).returncode]   # Stop removes only these
        p = self.proc = subprocess.Popen(["docker", "load"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=False); said = []; r = threading.Thread(target=lambda: said.append(p.stdout.read().decode(errors="replace")), daemon=True); r.start()
        try:
            try:
                with tarfile.open(fileobj=p.stdin, mode="w|", format=tarfile.PAX_FORMAT) as t:
                    def add(name, data): i = tarfile.TarInfo(name); i.size = len(data); t.addfile(i, io.BytesIO(data))
                    add("oci-layout", b'{"imageLayoutVersion":"1.0.0"}'); add("index.json", json.dumps({"schemaVersion": 2, "mediaType": "application/vnd.oci.image.index.v1+json", "manifests": im["index"]}).encode()); add("manifest.json", json.dumps(im["manifest"]).encode())
                    for d, n in im["blobs"]: i = tarfile.TarInfo("blobs/sha256/" + d); i.size = n; b = Blob(self, d); t.addfile(i, b); b.end()
                p.stdin.close()
            except BrokenPipeError: pass   # docker gave up: it says why
            u = used()
            while p.poll() is None:
                if self.stop.is_set(): raise Stopped
                self.text = "Unpacking"; self.got = size + min(more * .99, max(0, used() - u)); self.tell(); time.sleep(.5)
        except BaseException: p.kill(); p.wait(); raise
        r.join(5); self.text = ""
        if p.returncode: raise Fault("Docker could not load the software. " + ((said or [""])[0].strip().splitlines() or ["No reason given"])[-1][:200])

    def first(self):
        """apps/<app>/setup.sh. The answers go in as ASK_…, never into a log or the state of the page."""
        env = {k: v for k, v in os.environ.items() if k not in ("DISPLAY", "WAYLAND_DISPLAY")} | {"ASK_" + k.upper(): v for k, v in self.answers.items()}; last = ""
        p = self.proc = subprocess.Popen(["sh", str(self.setup)], cwd=self.dir, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace", start_new_session=True)
        for l in p.stdout:
            if m := re.match(r"@ (\d+) (.*)", l): self.got, self.text = int(m[1]), m[2].strip(); self.tell(True)
            elif l.strip(): last = l.strip()
        if p.wait(): raise Stopped if self.stop.is_set() else Fault("The settings could not be made. " + last[:200])

    def cancel(self):
        self.stop.set()
        if self.step == len(self.STEPS) - 2 and self.proc:
            try: os.killpg(self.proc.pid, 15)
            except OSError: pass

    def clean(self):
        """After Stop: the box as it was. The images of other apps are not touched."""
        shutil.rmtree(self.part, ignore_errors=True)
        for t in self.new: subprocess.run(["docker", "image", "rm", t], capture_output=True)
