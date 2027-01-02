# Deck - Copyright (C) 2026 Conan Chang - SPDX-License-Identifier: AGPL-3.0-or-later
"""The load of the device over time, and its settings, for the page Device. Python only, nothing to install.
Read every second. The last hour is kept in memory (one point for 10 seconds), one average a minute on disk for 7 days."""
import bisect, contextlib, glob, json, os, pathlib, re, shutil, socket, sqlite3, subprocess, threading, time
from check import out, peaks
from shared.box import read
KEEP, KEYS = 7 * 86400, ("cpu", "gpu", "mem", "temp")
LAN = {"enP7p1s0": "LAN 1", "enP8p1s0": "LAN 2"}  # as printed beside the sockets of the E5-N, same names as in NVS


class Peaks:
    """The chip counts each time the device needs more power than its limit; it slows down for that moment. It keeps no times, so the deck writes down when, how much and which app ran (the owner, 2027-01-02).
    Kinds as NVIDIA numbers them: 1 the supply voltage is too low, 2 the average and 3 the momentary power is too high."""
    def __init__(self, db):
        d = os.environ.get("DECK_OC"); self.alerts = Alerts(db); self.db, self.apps, self.old, self.watt = db, [], None, None; self.f = {k: f for k in (1, 2, 3) if (f := next(iter(glob.glob(f"{d or '/sys/class/hwmon/hwmon*'}/oc{k}_event_cnt")), ""))}
        with db() as d:
            d.execute("CREATE TABLE IF NOT EXISTS peaks(ts INTEGER, kind INTEGER, n INTEGER, watt REAL, apps TEXT, PRIMARY KEY(ts, kind))"); d.execute("DELETE FROM peaks WHERE kind=0")

    def count(self): return {k: int(v) for k, f in self.f.items() if (v := read(f) or "").isdigit()}

    def look(self, watt):
        """Every second. watt: an average, so a very short peak was higher."""
        new, old, t = self.count(), self.old, round(time.time()); w = max((x for x in (watt, self.watt) if x is not None), default=None); self.old, self.watt = new, watt
        rows = [(t, k, n - old[k], w, ", ".join(self.apps)) for k, n in new.items() if k in old and n > old[k]] if old else []
        if rows:
            with self.db() as d: d.executemany("INSERT INTO peaks VALUES(?,?,?,?,?) ON CONFLICT(ts, kind) DO UPDATE SET n=n+excluded.n", rows); d.execute("DELETE FROM peaks WHERE ts<?", (t - 2 * 86400,)); [self.alerts.peak(d, *r) for r in rows]

    def recent(self, sec):
        """[(kind, how many, highest watt, apps)], or None when this device does not count them."""
        if not self.f: return None
        with self.db() as d: return [(k, n, w, sorted({a for x in (s or "").split(", ") if (a := x)})) for k, n, w, s in d.execute("SELECT kind, SUM(n), MAX(watt), GROUP_CONCAT(apps, ', ') FROM peaks WHERE ts>? GROUP BY kind ORDER BY kind", (time.time() - sec,))]


class Alerts:
    """Every alert of the device with its times, kept for 30 days (the owner, 2027-01-02). The same one again within 10 minutes goes on in its old row."""
    GAP = 600
    def __init__(self, db):
        self.db, self.on = db, {}
        with db() as d:
            d.execute("CREATE TABLE IF NOT EXISTS alerts(id INTEGER PRIMARY KEY, start INTEGER, end INTEGER, kind TEXT, text TEXT, n INTEGER, watt REAL, apps TEXT)")
            if not d.execute("SELECT 1 FROM alerts WHERE kind='begin'").fetchone(): d.execute("INSERT INTO alerts(start,end,kind) VALUES(?,?,'begin')", (round(time.time()),) * 2)

    def find(self, d, t, kind, apps=""): return d.execute("SELECT id, n, watt FROM alerts WHERE kind=? AND apps=? AND end>? ORDER BY end DESC LIMIT 1", (kind, apps, t - self.GAP)).fetchone()

    def add(self, d, t, kind, text, n=0, watt=None, apps=""):
        d.execute("DELETE FROM alerts WHERE kind!='begin' AND end<?", (t - 30 * 86400,)); return d.execute("INSERT INTO alerts(start,end,kind,text,n,watt,apps) VALUES(?,?,?,?,?,?,?)", (t, t, kind, text, n, watt, apps)).lastrowid

    def see(self, now):
        """now: the sentences that are true at this moment. The end is written once a minute, so it is right also after a power cut."""
        t, kinds = round(time.time()), {re.sub(r"[\d.,]+", "", s): s for s in now}
        if not kinds and not self.on: return
        new = [k for k in kinds if k not in self.on]; gone = [k for k in self.on if k not in kinds]; late = [k for k, (_, e) in self.on.items() if k in kinds and t - e >= 60]
        if new or gone or late:
            with self.db() as d:
                for k in new: r = self.find(d, t, k); self.on[k] = (r[0] if r else self.add(d, t, k, kinds[k]), t)
                for k in new + gone + late: d.execute("UPDATE alerts SET end=? WHERE id=?", (t, self.on[k][0])); self.on[k] = (self.on[k][0], t)
            for k in gone: del self.on[k]

    def peak(self, d, t, kind, n, watt, apps):
        r = self.find(d, t, f"power{kind}", apps)
        if r: d.execute("UPDATE alerts SET end=?, n=?, watt=? WHERE id=?", (t, r[1] + n, max((x for x in (r[2], watt) if x is not None), default=None), r[0]))
        else: self.add(d, t, f"power{kind}", "", n, watt, apps)

    def report(self, most=300):
        t = time.time(); on = {i for i, _ in list(self.on.values())}
        with self.db() as d: since = d.execute("SELECT start FROM alerts WHERE kind='begin'").fetchone()[0]; l = d.execute("SELECT id, start, end, kind, text, n, watt, apps FROM alerts WHERE kind!='begin' ORDER BY end DESC, start DESC LIMIT ?", (most,)).fetchall()
        rows = [{"from": a, "to": b, "now": b > t - self.GAP if k.startswith("power") else i in on, "text": peaks(int(k[5:]), n, w, x.split(", ") if x else []) if k.startswith("power") else s} for i, a, b, k, s, n, w, x in l]
        return {"since": max(since, round(t - 30 * 86400)), "rows": sorted(rows, key=lambda r: not r["now"]), "most": most}


def mean(v): v = [x for x in v if x is not None]; return round(sum(v) / len(v), 1) if v else None


class Usage:
    def __init__(self, folder, sensors, step=1.0, fine=10, minute=60):
        self.f, self.s, self.step, self.every, self.minute = pathlib.Path(folder) / "usage.db", sensors, step, fine, minute; self.rows, self.fine, self.lock = [], [], threading.Lock()
        with self.db() as d: d.execute("CREATE TABLE IF NOT EXISTS usage(ts INTEGER PRIMARY KEY, cpu REAL, gpu REAL, mem REAL, temp REAL)")
        self.peaks = Peaks(self.db)

    @contextlib.contextmanager
    def db(self):
        d = sqlite3.connect(self.f, timeout=10)
        try:
            with d: yield d
        finally: d.close()

    def run(self):
        ten = last = time.time()
        while True:
            time.sleep(self.step); t = time.time()
            try:
                r = self.s.load(); r["ts"] = t; self.peaks.look(r["power"])
                with self.lock: self.rows = self.rows[-150:] + [r]
                if not 0 <= t - ten < self.every: p = {"ts": round(t)} | self.sum(self.every); ten = t; self.fine = self.fine[-359:] + [p]
                if not 0 <= t - last < self.minute:
                    last = t; m = self.sum(self.minute)
                    with self.db() as d: d.execute("INSERT OR REPLACE INTO usage VALUES(?,?,?,?,?)", (round(t), *(m[k] for k in KEYS))); d.execute("DELETE FROM usage WHERE ts<?", (t - KEEP,))
            except Exception as e: print("usage:", type(e).__name__, e, flush=True)  # figures only: never stop the deck

    def sum(self, sec, keys=KEYS):
        t = time.time() - sec
        with self.lock: r = [x for x in self.rows if x["ts"] > t]
        return {k: mean(x[k] for x in r) for k in keys}

    def now(self): return self.sum(5, ("cpu", "gpu", "power"))

    def report(self, hours=24, ma=0):
        """About 360 points. gpu_ma: average of the GPU over the ma hours before each point."""
        now = time.time(); t0 = now - hours * 3600
        with self.db() as d: old = d.execute("SELECT ts,cpu,gpu,mem,temp FROM usage WHERE ts>? AND ts<=? ORDER BY ts", (t0 - ma * 3600, now)).fetchall()
        fine = [(p["ts"], *(p[k] for k in KEYS)) for p in self.fine if t0 < p["ts"] <= now] if hours <= 1 else []; cut = fine[0][0] if fine else now + 1
        rows = [r for r in old if t0 < r[0] < cut] + fine; w = hours * 3600 / 360 if len(rows) > 400 else .5; groups = {}
        for r in rows: groups.setdefault(int((r[0] - t0) / w), []).append(r)
        s = [{"ts": g[-1][0]} | {k: mean(r[i] for r in g) for i, k in enumerate(KEYS, 1)} for _, g in sorted(groups.items())]
        if ma:
            v = [(r[0], r[2]) for r in old if r[2] is not None]; ts = [x[0] for x in v]; add = [0]
            for x in v: add.append(add[-1] + x[1])
            for p in s: a, b = bisect.bisect_right(ts, p["ts"] - ma * 3600), bisect.bisect_right(ts, p["ts"]); p["gpu_ma"] = round((add[b] - add[a]) / (b - a), 1) if b > a else None
        return {"hours": hours, "ma": ma, "series": s}


def ports():
    """The sockets and the Wi-Fi of the device, with their addresses."""
    try: ip = {x["ifname"]: next((a["local"] for a in x["addr_info"]), "") for x in json.loads(out("ip", "-j", "-4", "addr", "show", "scope", "global") or "[]")}
    except (ValueError, KeyError): ip = {}
    l = []
    for d in sorted(glob.glob("/sys/class/net/[ew]*")):
        n = os.path.basename(d); w = os.path.isdir(d + "/wireless")
        if not os.path.exists(d + "/device"): continue
        up = read(d + "/operstate") == "up"; r = {"name": "Wi-Fi" if w else LAN.get(n, n), "up": up, "ip": ip.get(n, ""), "text": ""}
        if w and up: m = re.search(r"^yes:(.*):(\d+)$", out("nmcli", "-t", "-f", "ACTIVE,SSID,SIGNAL", "dev", "wifi", "list", "ifname", n, "--rescan", "no"), re.M); r["text"] = re.sub(r"\\(.)", r"\1", m[1]) + f", signal {m[2]} %" if m else ""
        elif up and (s := read(d + "/speed") or "").isdigit(): r["text"] = f"{int(s) // 1000} Gbit/s" if int(s) >= 1000 else f"{s} Mbit/s"
        l.append(r)
    return l + ([{"name": "Tailscale", "up": True, "ip": ip["tailscale0"], "text": ""}] if ip.get("tailscale0") else [])


_seen, _lock = [0.0, None], threading.Lock()
def settings():
    """What is set on the device. Only read; asked again after 10 seconds."""
    with _lock:
        if _seen[1] and time.monotonic() - _seen[0] < 10: return _seen[1]
        t = dict(l.split("=", 1) for l in out("timedatectl", "show").splitlines() if "=" in l); panic = int(read("/proc/sys/kernel/panic") or 0)
        try: nosleep = os.readlink("/etc/systemd/system/suspend.target") == "/dev/null"
        except OSError: nosleep = False
        _seen[:] = time.monotonic(), {"name": socket.gethostname(), "since": round(time.time() - float((read("/proc/uptime") or "0").split()[0])), "power": next(iter(re.findall(r"Mode: *(\S+)", out("nvpmodel", "-q"))), ""),
            "zone": t.get("Timezone") or read("/etc/timezone") or "", "ntp": t.get("NTP") == "yes", "synced": t.get("NTPSynchronized") == "yes", "recovery": panic if panic > 0 else 0, "nosleep": nosleep, "ports": ports()}
        return _seen[1]


class Disks:
    """What fills each disk. Counting takes some seconds, so it is done beside the page and kept for 10 minutes."""
    def __init__(self, parts): self.parts, self.seen, self.at, self.lock = parts, None, 0.0, threading.Lock()

    def show(self):
        if time.monotonic() - self.at > 600 or not self.at:
            if self.lock.acquire(False): threading.Thread(target=self.count, daemon=True).start()
        return self.seen or {"disks": None}

    def count(self):
        try: self.seen = {"disks": self.look(), "at": round(time.time())}
        except Exception as e: print("disks:", type(e).__name__, e, flush=True)
        finally: self.at = time.monotonic(); self.lock.release()

    def look(self):
        """parts(): (name, folders, note). One du for all: a file with two names counts once."""
        P = [(n, [f for f in F if os.path.isdir(f)], note) for n, F, note in self.parts()]; F = [f for _, l, _ in P for f in l]; size = {}
        if F:
            r = subprocess.run(["nice", "-n", "19", "du", "-xs", "-B1", "--", *F], capture_output=True, text=True, timeout=300, stdin=subprocess.DEVNULL)  # folders of root are left out, they land in "System and other"
            for l in r.stdout.splitlines(): b, _, f = l.partition("\t"); size[f] = int(b)
        disks = {os.stat("/").st_dev: ["System disk", "/"]}
        for l in (read("/proc/mounts") or "").splitlines():
            dev, at, kind = l.split()[:3]; at = at.replace("\\040", " ")
            if dev.startswith("/dev/") and kind in ("ext4", "xfs", "btrfs") and not at.startswith(("/boot", "/snap", "/var/", "/etc/", "/usr/")):
                with contextlib.suppress(OSError): disks.setdefault(os.stat(at).st_dev, [f"Disk at {at}", at])
        try: d = {x["Type"]: x["Size"] for x in map(json.loads, out("docker", "system", "df", "--format", "{{json .}}", sec=60).splitlines())}
        except (ValueError, KeyError): d = {}
        l = []
        for dev, (name, at) in disks.items():
            u = shutil.disk_usage(at); rows, notes = [], []
            for n, fs, note in P:
                b = sum(size.get(f, 0) for f in fs if os.stat(f).st_dev == dev)
                if b: rows.append([n, b]); notes += [note] if note else []
            if at == "/": rows += [["Programs of the apps", number(d.get("Images"))], ["Left over from building apps", number(d.get("Build Cache"))]]
            rows = sorted(([n, round(b / 1e9, 1)] for n, b in rows if b >= 5e7), key=lambda x: -x[1]); rest, kept = round(u.used / 1e9 - sum(b for _, b in rows), 1), round((u.total - u.used - u.free) / 1e9, 1)
            rows += [r for r in (["System and other" if at == "/" else "Other", rest], ["Kept back by Linux", kept]) if r[1] >= .1]
            l.append({"name": name, "total": round(u.total / 1e9), "free": round(u.free / 1e9), "rows": rows, "note": " ".join(notes) if at != "/" else ""})
        return l


def number(s):
    """Docker writes 44.07GB."""
    m = re.fullmatch(r"([\d.]+) ?([kMGT]?)B", s or ""); return float(m[1]) * {"": 1, "k": 1e3, "M": 1e6, "G": 1e9, "T": 1e12}[m[2]] if m else 0
