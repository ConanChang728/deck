# Deck - Copyright (C) 2026 Conan Chang - SPDX-License-Identifier: AGPL-3.0-or-later
"""Can this box run an app? look() reads the box, judge() compares it with the limits in app.json. It only reads, but for a short test of the graphics chip."""
import ctypes, glob, json, os, pathlib, re, shutil, socket, subprocess, sys, threading, time, urllib.error, urllib.request, uuid
MODULES = {"p3767-0000": "Jetson Orin NX 16 GB", "p3767-0001": "Jetson Orin NX 8 GB", "p3767-0003": "Jetson Orin Nano 8 GB", "p3767-0004": "Jetson Orin Nano 4 GB", "p3767-0005": "Jetson Orin Nano 8 GB",
           "p3701-0000": "Jetson AGX Orin", "p3701-0004": "Jetson AGX Orin 32 GB", "p3701-0005": "Jetson AGX Orin 64 GB", "p3701-0008": "Jetson AGX Orin Industrial"}


def text(p):
    try: return pathlib.Path(p).read_text().replace("\0", " ").strip()
    except (OSError, UnicodeDecodeError): return ""


def out(*c, sec=15):
    try: r = subprocess.run(c, capture_output=True, text=True, timeout=sec, stdin=subprocess.DEVNULL); return r.stdout.strip() if r.returncode == 0 else ""
    except (OSError, subprocess.TimeoutExpired): return ""


def gpu():
    """Writes 16 MB on the graphics chip and reads it back. Run in its own process: python3 check.py gpu"""
    L = ctypes.CDLL("libcuda.so.1"); d, x, m, n, h = ctypes.c_int(), ctypes.c_void_p(), ctypes.c_uint64(), 4 << 20, (ctypes.c_uint * 4)()
    for f, *a in ((L.cuInit, 0), (L.cuDeviceGet, ctypes.byref(d), 0), (L.cuCtxCreate_v2, ctypes.byref(x), 0, d), (L.cuMemAlloc_v2, ctypes.byref(m), ctypes.c_size_t(n * 4))): assert f(*a) == 0
    assert L.cuMemsetD32_v2(m, 0x1234567, ctypes.c_size_t(n)) == 0 and L.cuMemcpyDtoH_v2(h, ctypes.c_uint64(m.value + n * 4 - 16), ctypes.c_size_t(16)) == 0 and set(h) == {0x1234567}; print("ok")


def port(p):
    with socket.socket() as s: s.settimeout(.5); return s.connect_ex(("127.0.0.1", p)) == 0


def online(u):
    if os.environ.get("DECK_FACTS"): return base()["net"]  # tests
    try: urllib.request.urlopen(u, timeout=6).close(); return True
    except urllib.error.HTTPError: return True
    except (OSError, ValueError): return False


def disks():
    """Where video can be kept: every disk that is in place, the largest one first, the system disk last."""
    seen, l = {os.stat("/").st_dev}, []
    for x in text("/proc/mounts").splitlines():
        dev, at, kind = x.split()[:3]; at = at.replace("\\040", " ")
        if not dev.startswith("/dev/") or kind not in ("ext4", "xfs", "btrfs") or at.startswith(("/boot", "/snap", "/var/", "/etc/", "/usr/")): continue
        try: n, u = os.stat(at).st_dev, shutil.disk_usage(at)
        except OSError: continue
        if n not in seen: seen.add(n); l.append((u.total, at.rstrip("/") + "/nvs-video", f"Second disk at {at}, {round(u.free / 1e9)} GB free"))
    h = pathlib.Path.home() / "nvs-video"; return [[p, t] for _, p, t in sorted(l, reverse=True)] + [[str(h), f"System disk, {round(shutil.disk_usage('/').free / 1e9)} GB free. Video shares it with everything else"]]


_cam, _camlock = [0.0, 0], threading.Lock()
def cameras(sec=1.5):
    """How many ONVIF cameras answer on the networks of the device. One question to all, the usual ONVIF search; nothing is logged in to. Asked at most once a minute."""
    with _camlock:
        if _cam[0] and time.monotonic() - _cam[0] < 60: return _cam[1]
        q = ('<?xml version="1.0" encoding="UTF-8"?><e:Envelope xmlns:e="http://www.w3.org/2003/05/soap-envelope" xmlns:w="http://schemas.xmlsoap.org/ws/2004/08/addressing" xmlns:d="http://schemas.xmlsoap.org/ws/2005/04/discovery" xmlns:dn="http://www.onvif.org/ver10/network/wsdl">'
             f'<e:Header><w:MessageID>uuid:{uuid.uuid4()}</w:MessageID><w:To>urn:schemas-xmlsoap-org:ws:2005:04:discovery</w:To><w:Action>http://schemas.xmlsoap.org/ws/2005/04/discovery/Probe</w:Action></e:Header><e:Body><d:Probe><d:Types>dn:NetworkVideoTransmitter</d:Types></d:Probe></e:Body></e:Envelope>').encode()
        try: ips = [a["local"] for x in json.loads(out("ip", "-j", "-4", "addr", "show", "up") or "[]") if re.match(r"e[nt]|w", x["ifname"]) for a in x["addr_info"]]
        except (ValueError, KeyError): ips = []
        seen, l = set(), []
        for ip in ips:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try: s.bind((ip, 0)); s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(ip)); s.sendto(q, ("239.255.255.250", 3702)); s.settimeout(.1); l.append(s)
            except OSError: s.close()
        end = time.monotonic() + sec
        while l and time.monotonic() < end:
            for s in l:
                try: b, a = s.recvfrom(65535); seen.update([a[0]] if b"NetworkVideoTransmitter" in b and a[0] not in ips else [])
                except OSError: pass
        for s in l: s.close()
        _cam[:] = time.monotonic(), len(seen); return _cam[1]


def base():
    """What the device is, and what is connected. Quick, so the page can ask for it often."""
    if os.environ.get("DECK_FACTS"): return json.loads(text(os.environ["DECK_FACTS"]))  # tests
    c = text("/proc/device-tree/compatible"); m = re.search(r"R(\d+).*?REVISION: *([\d.]+)", text("/etc/nv_tegra_release")); mem = {l.split(":")[0]: int(l.split()[1]) / 1048576 for l in text("/proc/meminfo").splitlines() if l.startswith("Mem")}
    known = next((MODULES[k] for k in re.findall(r"p\d{4}-\d{4}", c) if k in MODULES), "")
    root = "/var/lib/docker" if os.path.isdir("/var/lib/docker") else "/"
    return {"orin": "tegra234" in c, "module": known or text("/proc/device-tree/model") or "Not a Jetson", "l4t": f"{m[1]}.{m[2]}" if m else "", "ram": round(mem.get("MemTotal", 0), 1), "ram_free": round(mem.get("MemAvailable", 0), 1),
            "disk": round(shutil.disk_usage(root).free / 1e9), "cores": os.cpu_count(), "cameras": cameras(), "mic": mic(), "has_docker": bool(shutil.which("docker")), "screen": any(text(p) == "connected" for p in glob.glob("/sys/class/drm/card*-*/status"))}


def lost():
    """Disks that belong to this device (they are in its list) but are not there now."""
    here = {l.split()[1] for l in text("/proc/mounts").splitlines()}; l = [x.split() for x in text("/etc/fstab").splitlines() if x.startswith(("/dev/", "UUID=", "LABEL="))]
    return [x[1] for x in l if len(x) > 3 and x[1].startswith("/") and x[2] not in ("swap", "vfat") and "noauto" not in x[3].split(",") and x[1] not in here]


def mic(): return any(l.startswith("card") and "APE" not in l for l in out("arecord", "-l").splitlines())


def trouble(f):
    """What is wrong now, in sentences; nothing = all normal. mem and temp are averages of the last minute. A full disk of recordings is normal: the oldest make room."""
    l = [] if f["docker"] else ["Docker does not answer, so no app can start"]
    l += [f"{n}: {names(b)} {'does' if len(b) == 1 else 'do'} not work" for n, b in f["bad"]]
    if f.get("unlinked"): l.append(f"NVIDIA's part for Docker is missing, so {names(f['unlinked'])} cannot start. In a terminal: ~/deck/scripts/setup-device")
    if f["no_mic"]: l.append(f"{names(f['no_mic'])} is running, but no microphone is connected")
    l += [f"The disk at {d} is missing" for d in f["lost"]]
    if f["disk_free"] < min(10, f["disk_total"] / 10): l.append(f"The system disk is almost full, {f['disk_free']} GB are free")
    if (f["mem"] or 0) >= 96: l.append(f"The memory is almost full, {round(f['mem'])} % are in use")
    if (f["temp"] or 0) >= 85: l.append(f"The device is too hot, {round(f['temp'])} °C")
    return l + power(f.get("peaks"))


def power(l): return [peaks(k, n, w, apps, " in the last 10 minutes") + ". " + ("Check the power adapter and its cable" if k == 1 else "The chip slows down for each of these moments") for k, n, w, apps in l or []]
def peaks(kind, n, watt, apps, when=""): return ("The supply voltage was too low " if kind == 1 else "The power limit was reached ") + times(n) + when + (f", up to {round(watt)} W" if watt and kind != 1 else "") + (f", while {names(apps)} ran" if apps else "")


def times(n): return "once" if n == 1 else f"{n:,} times"


def look(ports=(), build=False):
    if os.environ.get("DECK_FACTS"): return base()
    t = {text(d + "/type"): text(d + "/temp") for d in glob.glob("/sys/class/thermal/thermal_zone*")}.get("tj-thermal", "")
    lan = [text(d + "/speed") for d in glob.glob("/sys/class/net/e[nt]*") if text(d + "/carrier") == "1"]
    return base() | {"lacks": out("bash", str(pathlib.Path(__file__).resolve().parent / "scripts/setup-device"), "missing", *["build"] * build).split(), "docker": out("docker", "info", "--format", "{{.DefaultRuntime}}"), "linked": "nvidia" in out("docker", "info", "--format", "{{json .Runtimes}}"), "compose": bool(out("docker", "compose", "version")), "gpu": out(sys.executable, str(pathlib.Path(__file__).resolve()), "gpu", sec=30) == "ok",
            "load": round(os.getloadavg()[1], 1), "power": next(iter(re.findall(r"Mode: *(\S+)", out("nvpmodel", "-q"))), ""), "temp": round(int(t) / 1000) if t.isdigit() else None,
            "lan": int(lan[0]) if lan and lan[0].isdigit() else 0, "net": online("https://github.com"), "clock": out("timedatectl", "show", "-p", "NTPSynchronized", "--value") == "yes", "ports": [p for p in ports if port(p)], "disks": disks()}


def size(f): return next((n for n in (4, 6, 8, 12, 16, 24, 32, 48, 64, 96, 128) if n >= f["ram"]), round(f["ram"]))  # Linux sees a bit less than is built in: 15.3 are 16 GB
def names(l): return l[0] if len(l) == 1 else ", ".join(l[:-1]) + " and " + l[-1]
PARTS = (("cam", "cameras", "an ONVIF camera"), ("mic", "mic", "a microphone"), ("screen", "screen", "a screen"))


def fit(lim, f, installed=False):
    """(why it cannot run here or '', what is not connected yet). The same limits as in judge(), which also looks at Docker and the ports."""
    if not f["orin"]: why = "an NVIDIA Jetson Orin"
    elif not f["l4t"].startswith("36."): why = "JetPack 6.2"
    elif size(f) < lim["ram"]: why = f"at least {lim['ram']} GB of memory"
    elif not installed and f["disk"] < lim["disk"]: why = f"{lim['disk']} GB of free storage"
    else: why = ""
    return why, [w for k, x, w in PARTS if lim.get(k) and not f.get(x)]


def tell(apps, f, by="Install"):
    """The device in plain sentences. apps: (id, name, limits, installed, terminal). For the page Device, and one text for each app before it is installed."""
    what, v = re.sub(r" \d+ GB$", "", f["module"]), f["l4t"]; has = f"{size(f)} GB of memory, {f['cores']} processor cores and {f['disk']} GB of free storage."
    dev = f"This device is an NVIDIA {what} with {has}" if what.startswith("Jetson") else f"This device is not an NVIDIA Jetson. It has {has}"
    can, cannot, lack, each = [], {}, [], {}; no = lambda miss: names(["no " + w.split(" ", 1)[1] for w in miss]) + (" have" if len(miss) > 1 else " has") + " been detected yet"
    for i, name, lim, installed, terminal in apps:
        why, miss = fit(lim, f, installed)
        if why:
            cannot.setdefault(why, []).append(name)
            each[i] = {"ok": False, "text": f"{dev} It is unable to run {name}, which needs {why}. Do you still want to see the full check?"}; continue
        can.append(name); t = f"{dev} It meets the hardware requirements of {name}"
        if miss: lack.append((name, miss)); t += f". However, {no(miss)}. You can install {name} now and connect {'them' if len(miss) > 1 else 'it'} later"
        each[i] = {"ok": True, "text": f"{t}. Do you want to continue?"}
    s = [dev]
    if v: s.append(f"It runs {'JetPack 6.2' if v.startswith('36.4') else 'Jetson Linux ' + v}.")
    if can: s.append(f"It is able to run {names(can)}{', one at a time' if len(can) > 1 else ''}.")
    want = [w for k, _, w in PARTS if any(l.get(k) for _, n, l, _, _ in apps if n in can)]
    if len(lack) == 1: s.append(f"However, {no(lack[0][1])}, which {lack[0][0]} needs.")
    elif lack: s.append("However, some accessories have not been detected yet: " + ", and ".join(f"{names(m)} for {n}" for n, m in lack) + ".")
    elif want: t = names(want); s.append(f"{t[0].upper()}{t[1:]} {'have' if len(want) > 1 else 'has'} been detected.")
    for why, n in cannot.items(): s.append(f"It is unable to run {names(n)}, which {'needs' if len(n) == 1 else 'need'} {why}.")
    new = [n for _, n, _, installed, terminal in apps if n in can and not installed and not terminal]
    if new and not f.get("has_docker", True): s.append(f"Docker, the program that {names(new)} run{'s' if len(new) == 1 else ''} in, is not there yet. {by} sets it up.")
    return {"text": " ".join(s), "apps": each}


def judge(name, lim, f, files, others=(), online=None, begun=False, script=None):
    """Rows of (ok | warn | do | no, part, words). "do": Install sets it up. files: GB of the install files, or 0. One "no" stops the install. online: how to get the app without install files (docs/ONLINE.md). begun: an install was broken off. script: the app is installed by commands in a terminal; {} = there are none yet."""
    by = "The install script" if script is not None else "Install"
    if online: lim = lim | {"disk": 5 if begun else online["disk"]}
    must, more = [], []; M = lambda k, a, b: must.append([k, a, b]); W = lambda good, a, b, bad="": more.append(["ok" if good else "warn", a, b if good else bad or b])
    M("no" if not f["orin"] else "ok" if "Orin NX" in f["module"] else "warn", "Device", f["module"] + ("" if "Orin NX" in f["module"] else ". Not tried on this model yet" if f["orin"] else f". {name} needs a Jetson Orin"))
    v = f["l4t"]; M("ok" if v.startswith("36.4") else "warn" if v.startswith("36.") else "no", "System", "JetPack 6.2" if v.startswith("36.4") else f"Jetson Linux {v or 'not found'}. " + ("Not tried, JetPack 6.2 is best" if v.startswith("36.") else "JetPack 6.2 is needed"))
    if script is not None:
        if not script: M("no", "Install script", f"{name} is not public yet. Its script comes here when it is")
        else: M(*(("ok", "Install script", f"Ready. It loads about {script['load']} from the internet and takes {script['time']}") if f["net"] else ("no", "Internet", "Connect the device to the internet: the script loads the app from there")))
    elif online:
        gb = sum(x["size"] for x in online["files"] + online.get("pull", [])) / 1e9; a, b = online["minutes"]
        M("ok" if f["net"] else "no", "App files", f"{'An install was broken off. It goes on with what is here already. In all: a' if begun else 'A'}bout {gb:.0f} GB from the internet, then this device builds the app. {a} to {b} minutes" if f["net"] else "Connect the device to the internet: Install loads the app from there")
    else: M(*(("ok", "Install files", f"Found, {files:.0f} GB") if files else ("no", "Install files", f"Not found. {name} is not on GitHub yet, only the Deck is. Copy the folder deck-package to your home folder on this device, or plug in the USB stick with it. Then press Check Again")))
    todo = [w for k, w in (("alsa-utils", "sound tools"), ("nvidia-l4t-gstreamer", "NVIDIA's video parts"), ("nvidia-l4t-cuda", "NVIDIA's graphics parts")) if k in f.get("lacks", ())]; bad = f["docker"] != "nvidia" and not (script and f.get("linked")) or not f["compose"]
    gone = [] if not bad else [f"Docker (the program that {name} runs in)"] if not f.get("has_docker", bool(f["docker"])) else [w for w, x in (("Docker Compose", not f["compose"]), ("NVIDIA's part that connects Docker with the graphics chip", f["docker"] != "nvidia" and not f.get("linked"))) if x] or ["the right connection of Docker with the graphics chip"]
    if script is not None and not script.get("docker"): pass
    elif bad or todo: t = f"Not there yet: {names(gone + todo)}. "; M(*(("do", "Docker", t + f"{by} sets it up first. The device asks for its password") if f["net"] else ("no", "Docker", t + f"Connect the device to the internet: {by[0].lower() + by[1:] if script is not None else by} loads it from there")))
    else: M("ok", "Docker", "Ready, and it can use the graphics chip")
    M(*(("ok", "Graphics chip", "Short test passed") if f["gpu"] else ("do", "Graphics chip", "Can be tested only after NVIDIA's parts are there") if "nvidia-l4t-cuda" in f.get("lacks", ()) else ("no", "Graphics chip", "The short test failed. Restart the device and check again")))
    M("ok" if size(f) >= lim["ram"] else "no", "Memory", f"{size(f)} GB in the device, {lim['ram']} GB needed")
    M("ok" if f["disk"] >= lim["disk"] else "no", "Storage", f"{f['disk']} GB free, {lim['disk']} GB needed")
    M("no" if f["ports"] else "ok", "Ports", f"Port {', '.join(map(str, f['ports']))} is used by another program" if f["ports"] else "Free")
    if others and script is not None: M("no", "Memory in use", f"Quit {names(list(others))} first. The installation needs the memory")
    elif others and online: M("no", "Memory in use", f"Quit {names(list(others))} first. Building the app needs the memory")
    elif others: W(False, "Memory in use", f"{' and '.join(others)} is running. You can install now, but {name} starts only after you quit it")
    if lim.get("net"): W(f["net"], "Internet", "Connected", f"Not connected. {lim['net']}")
    W(f["cores"] >= 6 and f["load"] < f["cores"], "Processor", f"{f['cores']} cores, " + ("not too busy" if f["load"] < f["cores"] else "very busy now"))
    W((f["temp"] or 0) < 85 and f["power"] not in ("7W", "10W", "15W"), "Power and heat", " and ".join(x for x in (f["power"] and f"{f['power']} mode", f["temp"] is not None and f"{f['temp']} °C") if x) or "Not known")
    if f.get("peaks") is not None: n = sum(x[1] for x in f["peaks"]); W(not n, "Power limit", "Not reached in the last 24 hours", f"Reached {times(n)} in the last 24 hours. The chip slows down for these moments")
    W(f["lan"] > 0, "Network cable", f"Connected, {f['lan']} Mbit/s", "Not connected"); W(f["clock"], "Clock", "The time is right", "Not set by the internet yet")
    if lim.get("video"): W(len(f["disks"]) > 1, "Video disk", "Second disk found", "Only the system disk. Fine for a test, a second disk is better")
    if lim.get("cam"): n = f.get("cameras") or 0; W(n > 0, "ONVIF camera", f"{n} found", "None found on the network yet. You can add cameras later")
    if lim.get("mic"): W(f["mic"], "Microphone", "Found", "None found. Plug one in before the first meeting")
    if lim.get("screen"): W(f["screen"], "Screen", "Connected", "None connected")
    return {"must": must, "more": more, "ok": all(x[0] != "no" for x in must)}


if __name__ == "__main__" and sys.argv[1:] == ["gpu"]: gpu()
