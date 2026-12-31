# Deck - Copyright (C) 2026 Conan Chang - SPDX-License-Identifier: AGPL-3.0-or-later
"""Installs an app without the folder deck-package: its code and AI models from their public places, NVIDIA's parts from NVIDIA, and the images are built on the device.
What to get stands in app.json, install.online; docs/ONLINE.md explains it. A broken connection is waited for, and what is there already is not loaded twice."""
import hashlib, http.client, json, os, pathlib, re, shutil, signal, socket, subprocess, threading, time, urllib.error, urllib.parse, urllib.request
import check
from install import Fault, Install, Stopped

SOCK = "/var/run/docker.sock"; PAUSE = json.loads(os.environ.get("DECK_PAUSE", "[2, 15]")); SPEED = 8e6  # bytes a second, only to weigh the steps against each other


class Docker(http.client.HTTPConnection):
    """Docker's own interface: its command says no bytes while it loads an image."""
    def __init__(self): super().__init__("docker", timeout=120)
    def connect(self): self.sock = socket.socket(socket.AF_UNIX); self.sock.settimeout(self.timeout); self.sock.connect(os.environ.get("DECK_DOCKER", SOCK))


def there(image, commit=""):
    """Is the image here? With commit: and was it built here from that commit?"""
    r = subprocess.run(["docker", "image", "inspect", "--format", '{{index .Config.Labels "deck.code"}}' if commit else "x", image], capture_output=True, text=True); return r.returncode == 0 and (not commit or r.stdout.strip() == commit)


class Online(Install):
    STEPS = ["Load the app and its AI models", "Load NVIDIA's parts", "Build the app on this device", "Set it up", "Start and test"]
    def __init__(self, recipe, *a, **k): super().__init__(*a, **k); self.r = recipe

    # ---- the steps
    def run(self):
        if self.device: self.ready()
        if self.dir.exists(): raise Fault(f"The folder {self.dir} is there already. Rename it or move it away first")
        r = self.r; files, pulls, builds = r["files"], r.get("pull", []), r["build"]; f, p, b = sum(x["size"] for x in files), sum(x["size"] for x in pulls), sum(x["sec"] for x in builds)
        self.weight = [f / SPEED, p / SPEED * 1.4, b, 120, 60]; self.tags = [x.get("tag") or x["image"] for x in pulls] + [x["image"] for x in builds]; self.new = [t for t in self.tags if not there(t)]
        fresh = not self.cache(); self.part.mkdir(parents=True, exist_ok=True)
        self.begin(0, f, "Loading the code"); self.code(r["code"]); self.text = ""
        for x in files: self.file(x)
        self.begin(1, p)
        for x in pulls: self.pull(x)
        self.begin(2, b)
        for x in builds: self.build(x)
        if fresh: subprocess.run(["docker", "builder", "prune", "-af"], capture_output=True)   # only what this install left; 20 GB and more
        self.begin(3, 100, "Making the settings"); self.part.rename(self.dir)
        try: self.first()
        except BaseException: self.dir.rename(self.part); raise
        self.begin(4, 100, "Starting"); self.tell(True)

    # ---- a connection that breaks
    def retry(self, what, job, tries=5, bad="could not be loaded"):
        """Does job() until it works. Without internet it waits, half a day if it must; with internet a fault counts, and tries of them in a row are the end."""
        n, end, was = 0, time.monotonic() + 43200, self.text
        while True:
            if self.stop.is_set(): raise Stopped
            got = self.got
            try: r = job(); self.text = was; return r
            except Stopped: raise
            except (OSError, http.client.HTTPException, ValueError) as e:
                if self.stop.is_set(): raise Stopped
                if getattr(e, "errno", None) == 28: raise
                if isinstance(e, urllib.error.HTTPError) and e.code in (401, 403, 404, 410): raise Fault(f"{what} is not there any more ({e.code}). Update the Deck and try again")
                net = check.online("https://github.com")
                n = 0 if self.got > got or not net else n + 1
                if n >= tries or time.monotonic() > end: raise Fault(f"{what} {bad}. {str(e)[:200]}")
                self.text = "The connection was lost. It tries again by itself" if net else "No internet. It goes on by itself when it is back"; self.tell(True)
                if self.stop.wait(PAUSE[0] if n < 2 else PAUSE[1]): raise Stopped
                self.text = was

    def code(self, c):
        """One exact commit: its name is the check of what comes."""
        g = lambda *a: self.sh(["git", "-C", str(self.part / ".code"), *a])
        def get():
            shutil.rmtree(self.part / ".code", ignore_errors=True); (self.part / ".code").mkdir(parents=True); g("init", "-q"); g("fetch", "-q", "--depth", "1", c["git"], c["commit"]); g("checkout", "-q", c["commit"])
        if not (self.part / ".code-is").is_file() or (self.part / ".code-is").read_text() != c["commit"]:
            self.retry("The code of the app", get)
            for x in (self.part / ".code").iterdir():
                to = self.part / x.name
                if to.is_dir() and x.is_dir() and x.name != ".git": shutil.copytree(x, to, dirs_exist_ok=True, symlinks=True); shutil.rmtree(x)   # a folder with models of a run before
                else: shutil.rmtree(to) if to.is_dir() else to.unlink(missing_ok=True); x.rename(to)
            (self.part / ".code").rmdir(); (self.part / ".code-is").write_text(c["commit"])

    def sh(self, cmd, sec=900):
        p = self.proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace", start_new_session=True, env=os.environ | {"GIT_TERMINAL_PROMPT": "0"}); end = time.monotonic() + sec; said = []
        t = threading.Thread(target=lambda: said.extend(p.stdout), daemon=True); t.start()
        while p.poll() is None:
            if self.stop.is_set() or time.monotonic() > end: self.kill(p); raise Stopped if self.stop.is_set() else OSError("It took too long")
            time.sleep(.1)
        t.join(5)
        if p.returncode: raise OSError(([l.strip() for l in said if l.strip()] or ["No reason given"])[-1])

    @staticmethod
    def kill(p):
        try: os.killpg(p.pid, signal.SIGKILL)
        except OSError: pass
        p.wait()

    def file(self, x):
        """One file, from where it was broken off. It gets its name only after the check."""
        to, name = self.part / x["path"], x["path"].split("/")[-1]; tmp = to.with_name(to.name + ".part"); to.parent.mkdir(parents=True, exist_ok=True); start = self.got
        if to.is_file() and to.stat().st_size == x["size"]: self.count(x["size"]); return
        def get():
            have = tmp.stat().st_size if tmp.exists() else 0
            if have > x["size"]: tmp.unlink(); have = 0
            self.got = start + have; self.tell()
            while have < x["size"]:
                q = urllib.request.Request(x["url"], headers={"Range": f"bytes={have}-", "User-Agent": "deck"} if have else {"User-Agent": "deck"})
                with urllib.request.urlopen(q, timeout=30) as r, open(tmp, "ab" if r.status == 206 else "wb") as f:
                    if r.status != 206: have = 0; self.got = start
                    n = 0
                    while c := r.read(min(1 << 20, x["size"] - have)):
                        if self.stop.is_set(): raise Stopped
                        f.write(c); have += len(c); n += len(c); self.count(len(c))
                    if not n: raise OSError("The connection ended")
            h = hashlib.sha256()
            with open(tmp, "rb") as f:
                while c := f.read(1 << 22):
                    if self.stop.is_set(): raise Stopped
                    h.update(c)
            if h.hexdigest() != x["sha256"]: tmp.unlink(); self.got = start; raise ValueError("The file is not the right one")
            tmp.replace(to)
        self.retry(f"The file {name}", get)

    def pull(self, x):
        """An image by its checksum. docker keeps the layers that are complete."""
        tag, start = x.get("tag") or x["image"], self.got; repo, _, at = x["image"].partition("@")
        if not at: repo, _, at = x["image"].rpartition(":")
        if tag not in self.new and there(tag): self.count(x["size"]); return
        def get():
            c = Docker(); size, down, out = {}, {}, {}
            try:
                c.request("POST", "/images/create?" + urllib.parse.urlencode({"fromImage": repo, "tag": at, "platform": "linux/arm64"})); r = c.getresponse()
                if r.status != 200: raise OSError(json.loads(r.read() or b"{}").get("message", f"Docker says {r.status}"))
                while l := r.readline():
                    if self.stop.is_set(): raise Stopped
                    m = json.loads(l); i, s, d = m.get("id"), m.get("status", ""), m.get("progressDetail") or {}
                    if m.get("error"): raise OSError(m["error"])
                    if d.get("total"): size[i] = max(size.get(i, 0), d["total"]) if s == "Downloading" else size.get(i, d["total"])
                    if s == "Downloading": down[i] = d.get("current", 0)
                    elif s in ("Download complete", "Verifying Checksum"): down[i] = size.get(i, 0)
                    elif s == "Extracting": down[i] = size.get(i, 0); out[i] = min(1, d.get("current", 0) / d["total"]) if d.get("total") else 0
                    elif s in ("Pull complete", "Already exists"): down[i] = size.get(i, 0); out[i] = 1
                    self.text = "Unpacking" if s == "Extracting" else ""; self.got = start + min(x["size"], int(sum(down.values()) * .7 + sum(size.get(k, 0) * v for k, v in out.items()) * .3)); self.tell()
            finally: c.close()   # docker stops loading when nobody listens
            if x.get("tag"):
                c = Docker(); c.request("POST", f"/images/{urllib.parse.quote(x['image'], safe='')}/tag?" + urllib.parse.urlencode(dict(zip(("repo", "tag"), x["tag"].rsplit(":", 1))))); r = c.getresponse(); r.read(); c.close()
                if r.status != 201: raise OSError("The image could not be named")
        self.retry(f"{repo.split('/')[-1]} of {repo.split('/')[0]}", get); self.got = start + x["size"]; self.text = ""; self.tell()

    def build(self, x):
        """docker build. How far: the compiler counts its files ([12/345]), else the time it took on our device."""
        start, name = self.got, x["image"].split(":")[0]; self.text = f"Building {name}"
        if there(x["image"], self.r["code"]["commit"]): self.got += x["sec"]; self.tell(); return
        def run():
            t0, far, last = time.monotonic(), 0, []; cmd = ["docker", "build", "--progress=plain", "-t", x["image"], "--label", f"deck.code={self.r['code']['commit']}", *(["--target", x["target"]] if x.get("target") else []), *[w for k, v in x.get("args", {}).items() for w in ("--build-arg", f"{k}={v}")], "-f", str(self.part / x["dir"] / x.get("file", "Dockerfile")), str(self.part / x["dir"])]
            p = self.proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace", start_new_session=True, env=os.environ | {"DOCKER_BUILDKIT": "1"}); note = {}
            def hear():
                for l in p.stdout:
                    if l.strip(): last.append(l.strip()); del last[:-40]
                    if m := re.search(r"\[(\d+)/(\d+)\] (?:Building|Linking|Generating)", l): note.update(n=int(m[1]), of=int(m[2]))
            t = threading.Thread(target=hear, daemon=True); t.start()
            while p.poll() is None:
                if self.stop.is_set(): self.kill(p); raise Stopped
                far = max(far, min(.95, (time.monotonic() - t0) / x["sec"]) if not note else .1 + .85 * note["n"] / note["of"]); self.text = f"Building {name}" + (f": {note['n']} of {note['of']}" if note else ""); self.got = start + far * x["sec"]; self.tell(); time.sleep(.5)
            t.join(5)
            if p.returncode: raise OSError(next((re.sub(r"^#\d+ ([\d.]+ )?", "", l) for l in reversed(last) if re.search("error", l, re.I)), last[-1] if last else "No reason given"))
        self.retry(name, run, 2, "could not be built"); self.got = start + x["sec"]; self.tell()

    def cache(self):
        """Is something left from builds before? Then it belongs to somebody else and stays."""
        r = subprocess.run(["docker", "system", "df", "--format", "{{.Type}} {{.Size}}"], capture_output=True, text=True).stdout; m = re.search(r"Build Cache (\S+)", r); return not m or not m[1].startswith("0")

    def cancel(self): self.stop.set(); super().cancel()
