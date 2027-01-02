# Deck - Copyright (C) 2026 Conan Chang - SPDX-License-Identifier: AGPL-3.0-or-later
"""python3 tests/test_deck.py : the server with pretend apps. About 30 seconds, nothing to install."""
import functools, http.server, json, os, pathlib, re, shutil, subprocess, sys, tarfile, tempfile, threading, time, unittest, urllib.error, urllib.request
sys.path.insert(0, str(pathlib.Path(__file__).parent)); from fake import docker, handler, make
ROOT = pathlib.Path(__file__).resolve().parent.parent; PORT = int(os.environ.get("DECK_TEST_PORT", 8198)); WEB = PORT + 1  # another port each: parts of it can run side by side


class T(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.t = pathlib.Path(self.tmp.name) / "x"; env = os.environ | make(self.t, WEB) | {"DECK_PORT": str(PORT), "DECK_ONE_CLICK": "0" if "scripts" in self._testMethodName else "1"}
        self.sock = docker(self.t); self.web = http.server.ThreadingHTTPServer(("127.0.0.1", WEB), handler(self.t)); threading.Thread(target=self.web.serve_forever, daemon=True).start()
        self.env = env; self.p = subprocess.Popen([sys.executable, str(ROOT / "server.py")], env=env, stdout=subprocess.DEVNULL)
        for _ in range(50):
            try: self.get("/api/state"); break
            except OSError: time.sleep(.1)

    def up(self):
        try: self.get("/api/state"); return True
        except OSError: return False

    def tearDown(self): self.p.terminate(); self.p.wait(); self.web.shutdown(); self.web.server_close(); self.sock.shutdown(); self.sock.server_close(); self.tmp.cleanup()
    def req(self, p, b=None, **h):
        r = urllib.request.Request(f"http://127.0.0.1:{PORT}{p}", None if b is None else json.dumps(b).encode(), {k.replace("_", "-"): v for k, v in h.items()})
        try:
            with urllib.request.urlopen(r, timeout=20) as f: return f.status, f.read()
        except urllib.error.HTTPError as e: return e.code, e.read()
    def raw(self, p):
        with urllib.request.urlopen(f"http://127.0.0.1:{PORT}{p}", timeout=20) as f: return f.status, {k.lower(): v for k, v in f.headers.items()}, f.read()
    def get(self, p): return json.loads(self.req(p)[1])
    def post(self, p, b=None): c, r = self.req(p, b or {}, x_deck="1"); return c, json.loads(r)
    def st(self): return {a["id"]: a["state"] for a in self.get("/api/state")["apps"]}
    def done(self):
        for _ in range(150):
            j = self.get("/api/state")["job"]
            if j["done"]: return j
            time.sleep(.1)
        self.fail("the job did not end")

    def test_start_switch_off(self):
        self.assertEqual(self.st(), {"one": "off", "two": "off", "three": "missing", "web": "online", "new": "missing", "term": "missing"})
        self.assertEqual(self.post("/api/apps/one/start")[0], 200); self.assertEqual(self.st()["one"], "starting"); self.assertEqual(self.post("/api/apps/two/start")[0], 409)  # one thing at a time
        self.assertTrue(self.done()["ok"]); self.assertEqual(self.st()["one"], "running"); self.assertIn("already", self.post("/api/apps/one/start")[1]["error"])
        c, r = self.post("/api/apps/two/start"); self.assertEqual((c, r["other"], r["note"]), (409, ["One"], "One stops.")); self.assertEqual(self.st()["one"], "running")  # it asks first
        self.post("/api/apps/two/start", {"switch": True}); self.assertTrue(self.done()["ok"]); s = self.st(); self.assertEqual((s["one"], s["two"]), ("off", "running"))
        self.post("/api/apps/two/off"); j = self.done(); self.assertTrue(j["ok"] and j["freed"] is not None); self.assertEqual(self.st()["two"], "off")

    def test_never_in_a_meeting(self):
        self.post("/api/apps/one/start"); self.done(); (self.t / "web/one.busy").write_text("live")
        for p, b in (("one/off", {}), ("two/start", {"switch": True})): c, r = self.post("/api/apps/" + p, b); self.assertEqual(c, 409); self.assertIn("A meeting is running", r["error"])
        self.assertEqual(self.st()["one"], "running")

    def test_faults_are_told(self):
        (self.t / "one.broken").touch(); self.post("/api/apps/one/start"); j = self.done(); self.assertFalse(j["ok"]); self.assertIn("The model is missing", j["text"])
        (self.t / "one.broken").unlink(); self.post("/api/apps/one/start"); self.done(); (self.t / "one.stuck").touch(); self.post("/api/apps/two/start", {"switch": True}); j = self.done(); self.assertFalse(j["ok"]); self.assertEqual(self.st()["two"], "off")  # the first one is still there: do not start the second
        (self.t / "web/one").unlink(); self.assertEqual(self.st()["one"], "starting")

    def test_page_does_not_answer(self):
        (self.t / "one/scripts/x").write_text(f"#!/bin/sh\ntouch {self.t}/run/one-app\n"); self.post("/api/apps/one/start"); j = self.done(); self.assertFalse(j["ok"]); self.assertIn("does not answer yet", j["text"])

    def test_lights(self):
        L = self.t / "leds"; self.assertEqual(self.post("/shared/device/light", {"which": "wifi", "on": False})[1], {"box": True, "wifi": False}); self.assertEqual((L / "wlan-led/link").read_text(), "0"); self.assertEqual(json.loads((self.t / "data/lights.json").read_text()), {"box": True, "wifi": False})
        s = self.t / "one/scripts/x"; s.write_text(s.read_text() + f"echo 1 > {L}/wlan-led/link\n"); self.post("/api/apps/one/start"); self.assertTrue(self.done()["ok"]); self.assertEqual(self.get("/api/state")["lights"]["wifi"], False)  # an app switched it on: it stays as chosen
        self.assertEqual(self.post("/shared/device/light", {"which": "wifi", "on": True})[1]["wifi"], True); (L / "sys-led/brightness").unlink(); self.assertEqual(self.post("/shared/device/light", {"which": "box", "on": False})[0], 409); self.assertEqual(self.post("/shared/device/light", {"which": "../x", "on": False})[0], 400)

    def test_app_of_the_terminal(self):
        s = lambda: self.st()["term"]; self.assertIn("# Term", self.req("/readme/term")[1].decode()); self.assertEqual((self.req("/readme/one")[0], self.req("/readme/nothing")[0]), (404, 404)); (self.t / "term-here").touch(); self.assertEqual(s(), "off")
        for k in ("start", "off"): self.assertEqual(self.post("/api/apps/term/" + k)[0], 409)
        (self.t / "term.on").touch(); self.assertEqual(s(), "running"); c, r = self.post("/api/apps/one/start", {"switch": True}); self.assertEqual(c, 409); self.assertIn("Stop it first in a terminal: term stop", r["error"]); self.assertNotIn("term-here", self.req("/api/state")[1].decode())
        (self.t / "term.on").unlink(); self.assertEqual(self.post("/api/apps/one/start")[0], 200); self.assertTrue(self.done()["ok"])

    def test_scripts(self):
        """The normal way: the check, then commands to copy. Nothing is installed by the Deck."""
        F = self.t / "facts.json"; f = json.loads(F.read_text()); row = lambda i, n: next((x for x in self.get("/api/check/" + i)["must"] if x[1] == n), None)
        r = self.get("/api/check/new"); self.assertTrue(r["ok"] and r["scripts"]); self.assertEqual((r["ask"], r["setup"]), ([], False)); self.assertIn("about 11 GB from the internet and takes two hours", row("new", "Install script")[2]); self.assertIsNone(row("term", "Docker")); self.assertEqual(self.post("/api/apps/new/install", {"answers": {}})[0], 404); self.assertFalse((self.t / "new").exists())
        F.write_text(json.dumps(f | {"docker": "", "compose": False})); self.assertEqual(row("new", "Docker")[0], "do"); self.assertIn("The install script sets it up", row("new", "Docker")[2]); F.write_text(json.dumps(f | {"docker": "runc", "linked": True})); self.assertEqual(row("new", "Docker")[0], "ok"); F.write_text(json.dumps(f | {"net": False})); self.assertFalse(self.get("/api/check/new")["ok"]); F.write_text(json.dumps(f))
        (self.t / "unbuilt").touch(); s = self.t / "new/scripts/x"; s.parent.mkdir(parents=True); s.write_text((self.t / "new-x").read_text()); s.chmod(0o755); self.assertEqual(self.st()["new"], "missing"); self.assertEqual(self.post("/api/apps/new/start")[0], 404)   # the code is there, the images not yet
        (self.t / "unbuilt").unlink(); time.sleep(4.2); self.assertEqual(self.st()["new"], "off"); self.assertEqual(self.post("/api/apps/new/start")[0], 200); self.assertTrue(self.done()["ok"]); shutil.rmtree(self.t / "one"); self.assertEqual(row("term", "Memory in use")[0], "no")

    def test_scripts_nvidia_part_missing(self):
        """the owner's new box, 12-31: Docker is there from docker.com, but nothing connects it with the graphics chip."""
        F = self.t / "facts.json"; f = json.loads(F.read_text()); F.write_text(json.dumps(f | {"docker": "runc", "has_docker": True, "linked": False})); r = next(x for x in self.get("/api/check/new")["must"] if x[1] == "Docker"); self.assertEqual(r[0], "do"); self.assertTrue(r[2].startswith("Not there yet: NVIDIA's part that connects Docker with the graphics chip. "), r)
        (self.t / "unlinked").touch(); w = lambda: self.get("/api/state")["trouble"] or []; self.assertTrue(any(any("NVIDIA's part for Docker is missing, so One and Two cannot start" in x for x in w()) or time.sleep(.2) for _ in range(40)), w()); (self.t / "unlinked").unlink(); self.assertTrue(any(not w() or time.sleep(.2) for _ in range(40)))

    def test_scripts_not_public(self):
        a = self.t / "apps/new/app.json"; j = json.loads(a.read_text()); del j["scripts"]; a.write_text(json.dumps(j)); self.p.terminate(); self.p.wait(); self.p = subprocess.Popen([sys.executable, str(ROOT / "server.py")], env=self.env, stdout=subprocess.DEVNULL)
        while not self.up(): time.sleep(.1)
        r = self.get("/api/check/new"); self.assertFalse(r["ok"]); self.assertIn("not public yet", r["must"][2][2])

    def test_summary(self):
        F = self.t / "facts.json"; f = json.loads(F.read_text()); g = lambda **k: (F.write_text(json.dumps(f | k)), self.get("/api/summary"))[1]
        r = g(); self.assertEqual(r["text"], "This device is an NVIDIA Jetson Orin NX with 16 GB of memory, 8 processor cores and 100 GB of free storage. It runs JetPack 6.2. It is able to run New and Term, one at a time. However, some accessories have not been detected yet: a USB microphone for New, and an ONVIF camera for Term.")
        self.assertTrue(r["apps"]["new"]["ok"]); self.assertIn("However, no USB microphone has been detected yet. You can install New now and connect it later. Do you want to continue?", r["apps"]["new"]["text"]); self.assertEqual(set(r["apps"]), {"new", "term"})
        self.assertTrue(g(cameras=2, mic=True)["text"].endswith("An ONVIF camera and a USB microphone have been detected.")); self.assertTrue(g(cameras=2)["text"].endswith("However, no USB microphone has been detected yet, which New needs."))
        r = g(ram=7.4, module="Jetson Orin Nano 8 GB", cameras=1); self.assertIn("Jetson Orin Nano with 8 GB of memory", r["text"]); self.assertTrue(r["text"].endswith("It is able to run Term. An ONVIF camera has been detected. It is unable to run New, which needs at least 16 GB of memory.")); self.assertFalse(r["apps"]["new"]["ok"])
        self.assertTrue(g(orin=False, module="Not a Jetson", l4t="")["text"].endswith("It is unable to run New and Term, which need an NVIDIA Jetson Orin.")); self.assertIn("40 GB of free storage", g(disk=20)["apps"]["new"]["text"])

    def test_source_only_when_public(self):
        s = next(x for _ in range(100) if (x := {a["id"]: a["open"] for a in self.get("/api/state")["apps"]})["one"] or time.sleep(.1)); self.assertEqual([s["two"], s["three"]], [False, False])

    def test_license_words(self):
        """One spelling on every page (2027-01-02), and the links of a license part are whole."""
        for f in (*ROOT.glob("apps/*/app.json"), ROOT / "static/index.html", ROOT / "shared/shared.json", ROOT / "README.md", ROOT / "server.py"): self.assertNotIn("licence", f.read_text().lower(), f)
        for p, w in (("/license", b"AFFERO"), ("/readme", b"# Deck")): c, _, b = self.raw(p); self.assertEqual(c, 200); self.assertIn(w, b)
        for f in ROOT.glob("apps/*/app.json"):
            j = json.loads(f.read_text())
            if "license_text" in j: self.assertTrue(all(x["url"].startswith("https://github.com/") for x in j["license_links"]), f)

    def test_shared_is_apache(self):
        """shared/ goes into the other apps, one of them Apache-2.0: no AGPL file in it, and its license text is beside it."""
        self.assertIn("Apache License", (ROOT / "shared/LICENSE").read_text())
        for f in (*ROOT.glob("shared/*.py"), *ROOT.glob("shared/*.js")): self.assertIn("SPDX-License-Identifier: Apache-2.0", f.read_text().split("\n")[0], f)

    def test_no_box_in_words(self):
        for f in (*ROOT.glob("apps/*/app.json"), ROOT / "shared/shared.json", ROOT / "deck.json"): self.assertNotRegex(f.read_text(), r'(?i)"[^"]*(\b(this|the|a) box\b|\bbox LED)', f)

    def test_trouble(self):
        w = lambda want: next((x for _ in range(80) if (x := self.get("/api/state")["trouble"]) == want or time.sleep(.1)), self.get("/api/state")["trouble"]); self.assertEqual(w([]), [])
        (self.t / "docker.broken").touch(); d = ["Docker does not answer, so no app can start"]; self.assertEqual(w(d), d); (self.t / "docker.broken").unlink(); self.assertEqual(w([]), [])
        self.post("/api/apps/one/start"); self.done(); self.assertEqual(w([]), []); (self.t / "web/one").unlink(); b = ["One: its page does not work"]; self.assertEqual(w(b), b)

    def test_peaks(self):
        """The power limit (the owner, 2027-01-02): the 50 from before the deck are no alarm, new ones are, with the app that ran."""
        p = lambda: self.get("/shared/device/alerts"); w = lambda: self.get("/api/state")["trouble"] or []; time.sleep(1.5); self.assertEqual((p()["rows"], p()["peaks"], w()), ([], 50, [])); self.post("/api/apps/one/start"); self.done(); time.sleep(1); (self.t / "oc/oc3_event_cnt").write_text("53\n")
        self.assertTrue(any(w() or time.sleep(.1) for _ in range(60))); self.assertRegex(w()[0], r"^The power limit was reached 3 times in the last 10 minutes.*, while One ran\. The chip"); r = p()["rows"]; self.assertEqual([x["now"] for x in r], [True]); self.assertRegex(r[0]["text"], r"^The power limit was reached 3 times(, up to \d+ W)?, while One ran$"); (self.t / "oc/oc3_event_cnt").write_text("54\n"); time.sleep(1); self.assertIn("4 times", p()["rows"][0]["text"])
        (self.t / "oc/oc3_event_cnt").write_text("0\n"); time.sleep(1); self.assertEqual(len(p()["rows"]), 1); self.assertIn(["warn", "Power limit", "Reached 4 times in the last 24 hours. The chip slows down for these moments"], self.get("/api/check/new")["more"])

    def test_alerts(self):
        """Every alert gets a row with its times; the same one soon again stays in its row."""
        p = lambda: [(x["text"], x["now"]) for x in self.get("/shared/device/alerts")["rows"]]; d = "Docker does not answer, so no app can start"; w = lambda want: self.assertTrue(any(p() == want or time.sleep(.1) for _ in range(80)), p())
        w([]); [((self.t / "docker.broken").touch(), w([(d, True)]), (self.t / "docker.broken").unlink(), w([(d, False)])) for _ in range(2)]; r = self.get("/shared/device/alerts")["rows"][0]; self.assertGreater(r["to"], r["from"])
        sys.path.insert(0, str(ROOT)); import sqlite3
        with sqlite3.connect(self.t / "data/usage.db", timeout=10) as c: c.execute("UPDATE alerts SET start=start-5000, end=end-5000 WHERE kind!='begin'")
        (self.t / "docker.broken").touch(); w([(d, True), (d, False)]); (self.t / "docker.broken").unlink()

    def test_shared_page(self):
        """What the other apps pass on (shared/README.md): the page, its figures, and a mark that it is the Deck."""
        for p in ("state", "summary", "usage", "alerts", "disks", "settings"): c, h, b = self.raw("/shared/device/" + p); self.assertEqual((c, h["x-deck"]), (200, "1"), p); json.loads(b)
        c, h, b = self.raw("/shared/device-page.js"); self.assertEqual((c, h["x-deck"], h["content-type"].split(";")[0]), (200, "1", "text/javascript")); self.assertIn(b"customElements.define('device-page'", b); self.assertEqual(set(self.get("/shared/device/state")), {"box", "running", "time", "lights", "trouble"}); self.assertEqual(self.req("/shared/device/x")[0], 404); self.assertEqual(self.req("/shared/box.py")[0], 404)

    def test_light_from_an_app(self):
        """App page -> app server -> Deck -> the app's own /api/light: once around, no more."""
        self.post("/api/apps/two/start"); self.done(); self.assertEqual(self.get("/shared/device/state")["running"], ["Two"])
        q = urllib.request.Request(f"http://127.0.0.1:{WEB}/shared/device/light", json.dumps({"which": "wifi", "on": False}).encode(), {"content-type": "application/json", "x-deck": "1"}); r = json.load(urllib.request.urlopen(q, timeout=10))
        self.assertEqual(r, {"box": True, "wifi": False}); self.assertEqual((self.t / "light.asked").read_text().split(), ["forwarded", "own"])

    def test_device_alone(self):
        """An app in a container without the Deck: the same answers from its own copy; what it cannot know is left out."""
        code = """import sys, json, time, os; sys.path.insert(0, sys.argv[1]); os.environ["DEVICE_CONTAINER"] = "1"
from shared.device import Device
d = Device(sys.argv[2] + "/alone", lambda: ["Mine"], steps=(.2, 1, 2)); d.start(); time.sleep(3); open(os.environ["DECK_OC"] + "/oc3_event_cnt", "w").write("51"); time.sleep(2.5)
print(json.dumps({k: d.answer(k, "hours=1&ma=1") for k in ("state", "summary", "usage", "alerts", "disks", "settings", "x")} | {"light": d.light({"which": "wifi", "on": False}), "bad": d.light({"which": "x"})}))"""
        r = subprocess.run([sys.executable, "-c", code, str(ROOT), str(self.t)], env=os.environ | {"DECK_OC": str(self.t / "oc"), "DECK_LEDS": str(self.t / "leds"), "DEVICE_LOOK": "0.3", "PATH": str(self.t / "none")}, capture_output=True, text=True, timeout=60); self.assertEqual(r.returncode, 0, r.stderr); j = json.loads(r.stdout)
        self.assertEqual({k: v[0] for k, v in j.items()}, {"state": 200, "summary": 200, "usage": 200, "alerts": 200, "disks": 200, "settings": 200, "x": 404, "light": 200, "bad": 400}); s = j["state"][1]; self.assertEqual((s["running"], j["disks"][1], j["light"][1]["wifi"]), (["Mine"], {"disks": []}, False)); self.assertTrue(any("while Mine ran" in x for x in s["trouble"]), s)
        d = j["settings"][1]; self.assertEqual((d["ntp"], d["nosleep"], d["zone"], d["power"]), (None, None, "", "")); self.assertIn("while Mine ran", j["alerts"][1]["rows"][0]["text"]); self.assertNotIn("Docker", str(j["alerts"][1]["watch"])); self.assertGreater(len(j["usage"][1]["series"]), 1); self.assertIn("GB of memory", j["summary"][1]["text"])

    def test_trouble_words(self):
        sys.path.insert(0, str(ROOT)); import check
        ok = {"docker": True, "bad": [], "no_mic": [], "lost": [], "disk_free": 50, "disk_total": 249, "mem": 88, "temp": 64}; t = lambda **k: check.trouble(ok | k); self.assertEqual(t(), []); self.assertEqual(t(mem=None, temp=None), [])
        for k, v, s in (("bad", [("NVS", ["Recorder", "Search"])], "NVS: Recorder and Search do not work"), ("no_mic", ["MeetBox"], "MeetBox is running, but no USB microphone is connected"), ("lost", ["/media/x"], "The disk at /media/x is missing"), ("disk_free", 9, "The system disk is almost full, 9 GB are free"), ("mem", 97.2, "The memory is almost full, 97 % are in use"), ("temp", 86, "The device is too hot, 86 °C"), ("peaks", [(1, 1, None, [])], "The supply voltage was too low once in the last 10 minutes. Check the power adapter and its cable")): self.assertEqual(t(**{k: v}), [s])

    def test_new_device_without_docker(self):
        """The owner's second device, 12-31: only the Deck from GitHub. The words say why, and it is not a fault."""
        sys.path.insert(0, str(ROOT)); import check; from fake import FACTS; lim = {"ram": 8, "disk": 1}; t = lambda inst, **k: check.tell([("n", "NVS", lim, inst, False), ("t", "Term", lim, False, True)], FACTS | k)["text"]
        self.assertIn("Docker, the program that NVS runs in, is not there yet. Install sets it up.", t(False, has_docker=False)); [self.assertNotIn("Docker", x) for x in (t(False, has_docker=True), t(True, has_docker=False), t(False))]
        j = lambda n=1, **k: check.judge("NVS", lim, FACTS | {"docker": "", "compose": False, "ports": []} | k, n); r = {a: (k, b) for k, a, b in j(0)["must"]}; self.assertEqual((r["Docker"][0], r["Install files"][0]), ("do", "no")); self.assertIn("the program that NVS runs in). Install sets it up first", r["Docker"][1]); self.assertIn("NVS is not on GitHub yet", r["Install files"][1])
        self.assertTrue(j()["ok"]); self.assertFalse(j(net=False)["ok"]); r = {a: k for k, a, _ in j(docker="nvidia", compose=True, gpu=False, lacks=["nvidia-l4t-cuda"])["must"]}; self.assertEqual((r["Docker"], r["Graphics chip"]), ("do", "do"))
        for i in ("one", "two"): (self.t / i).rename(self.t / f"{i}-away")
        (self.t / "docker.broken").touch(); time.sleep(4); self.assertEqual(self.get("/api/state")["trouble"], [])

    def test_disks(self):
        (self.t / "video2").mkdir(); (self.t / "video2/a").write_bytes(os.urandom(1 << 20) * 120); (self.t / "one/.env").write_text(f"X=1\nWHERE={self.t}/video2\n"); sys.path.insert(0, str(ROOT)); import server; from shared import device
        self.assertEqual([device.number(x) for x in ("44.07GB", "0B", "1.5MB", "", None)], [44.07e9, 0, 1.5e6, 0, 0]); self.assertIsNone(self.get("/shared/device/disks")["disks"])
        r = next(x for _ in range(100) if (x := self.get("/shared/device/disks"))["disks"] or time.sleep(.1))["disks"]; rows = {n: g for d in r for n, g in d["rows"]}; self.assertEqual(rows.get("One: recordings"), .1, r); self.assertEqual(rows["Programs of the apps"], 1.5); self.assertEqual(r[0]["name"], "System disk"); self.assertNotIn("Two: recordings", rows)
        for d in r: self.assertAlmostEqual(sum(g for _, g in d["rows"]) + d["free"], d["total"], delta=2)

    def test_device(self):
        time.sleep(3.5); b = self.get("/api/state")["box"]; self.assertTrue(0 <= b["cpu"] <= 100 and b["mem_total"] > 1, b); r = self.get("/shared/device/usage?hours=1&ma=1"); self.assertGreater(len(r["series"]), 1); self.assertLessEqual({"ts", "cpu", "gpu", "mem", "temp", "gpu_ma"}, set(r["series"][-1]))
        for q in ("hours=2", "hours=x", "ma=5", "hours=1%27"): self.assertEqual(self.req("/shared/device/usage?" + q)[0], 400, q)
        d = self.get("/shared/device/settings"); self.assertLessEqual({"zone", "ntp", "ports", "recovery", "power"}, set(d)); self.assertIn("name", d["ports"][0])

    def test_usage_history(self):
        sys.path.insert(0, str(ROOT)); from shared import device
        u = device.Usage(self.t, None); t = int(time.time())
        with u.db() as d: d.executemany("INSERT INTO usage VALUES(?,?,?,?,?)", [(t - i * 60, 10, 100 if i < 60 else 0, 50, 40) for i in range(8 * 1440)])
        for h in (1, 24, 168): s = u.report(h, 2)["series"]; self.assertTrue(50 < len(s) <= 361, len(s)); self.assertEqual(s, sorted(s, key=lambda p: p["ts"])); self.assertGreater(s[0]["ts"], t - h * 3600 - 1); self.assertEqual(s[-1]["ts"], t)
        self.assertAlmostEqual(s[-1]["gpu_ma"], 50, delta=1); self.assertEqual(u.report(1, 0)["series"][-1]["gpu"], 100); self.assertNotIn("gpu_ma", u.report(1)["series"][0])

    def test_only_from_the_page(self):
        U = "/api/apps/one/start"; self.assertEqual(self.req(U, {})[0], 403); self.assertEqual(self.req(U, {}, x_deck="1", origin="http://evil.example")[0], 403); self.assertEqual(self.req("/", host="evil.example")[0], 403); self.assertEqual(self.req(U, {}, x_deck="1", host="evil.example")[0], 403)
        for p in ("/shot/one/app.json", "/shot/one/..%2fapp.json", "/shot/../server.py", "/../server.py", "/data/lights.json", "/shot/bad/a.svg"): self.assertEqual(self.req(p)[0], 404, p)
        self.assertEqual(self.req("/shot/one/a.svg")[0], 200); self.assertEqual(self.post("/api/apps/three/start")[0], 404); self.assertEqual(self.post("/api/apps/nothing/off")[0], 404); self.assertEqual(self.st()["one"], "off")
        self.assertNotIn("scripts/x", self.req("/api/state")[1].decode())  # commands and folders are not told

    def test_install(self):
        U, t = "/api/apps/new/", self.t; good = {"answers": {"admin": "bob", "password": "secret pw 1", "video": str(t / "v1")}}; r = self.get("/api/check/new"); self.assertTrue(r["ok"], r); self.assertEqual([x[1] for x in r["more"] if x[0] == "warn"], ["USB microphone"]); self.assertEqual(len(r["ask"][2]["options"]), 2)
        for k, v in (("password", "short"), ("admin", "Bob;x"), ("video", "/etc"), ("video", None)): c, e = self.post(U + "install", {"answers": good["answers"] | {k: v}}); self.assertEqual(c, 400, k)
        self.assertEqual(self.post(U + "install")[0], 400); self.assertEqual(self.post(U + "install", good)[0], 200); self.assertEqual(self.st()["new"], "installing"); self.assertEqual(self.post("/api/apps/one/start")[0], 409); seen = []
        while not (j := self.get("/api/state")["job"])["done"]: seen.append(j["pct"]); time.sleep(.05)
        print(seen)
        self.assertTrue(j["ok"], j); self.assertEqual((seen, j["pct"], j["after"]), (sorted(seen), 100, "Wait a little.")); self.assertGreater(len(set(seen)), 2); self.assertEqual(self.st()["new"], "running"); self.assertNotIn("secret", self.req("/api/state")[1].decode())
        self.assertEqual((t / "new/answers").read_text().strip(), f"bob secret pw 1 {t}/v1"); self.assertEqual((t / "new/models/m").stat().st_size, 3_001_000); self.assertFalse((t / "new.part").exists())
        with tarfile.open(t / "loaded.tar") as a: self.assertEqual(a.getnames()[:3], ["oci-layout", "index.json", "manifest.json"]); self.assertEqual(a.getmembers()[3].size, 4_500_000)
        self.assertEqual(self.get("/api/check/new")["error"], "New is already installed"); self.assertEqual(self.post(U + "install", good)[0], 409)

    def test_ready_means_the_parts_work(self):
        a = lambda: next(x for x in self.get("/api/state")["apps"] if x["id"] == "new"); (self.t / "part.broken").touch(); self.post("/api/apps/new/install", {"answers": {"admin": "bob", "password": "12345678", "video": str(self.t / "v1")}})
        for _ in range(300):
            if (j := self.get("/api/state")["job"])["done"]: break
            time.sleep(.1)
        self.assertEqual((j["done"], j["ok"], j["bad"], j["text"]), (True, False, ["Recorder"], "New is installed, but not all of it works yet")); self.assertEqual((a()["state"], a()["bad"], a()["lan"]), ("running", ["Recorder"], f"http://127.0.0.1:{WEB}/"))
        (self.t / "web/new.part").write_text("ok"); self.assertEqual(a()["bad"], []); self.assertNotIn("new.part", self.req("/api/state")[1].decode())
        self.post("/api/apps/one/start", {"switch": True}); self.done(); self.assertEqual(next(x for x in self.get("/api/state")["apps"] if x["id"] == "one")["lan"], "")  # port 9: nobody answers there

    def test_install_sets_the_device_up_first(self):
        F = self.t / "facts.json"; f = json.loads(F.read_text()); F.write_text(json.dumps(f | {"docker": ""})); a = {"answers": {"admin": "bob", "password": "12345678", "video": str(self.t / "v1")}}; job = lambda: self.get("/api/state")["job"]; go = lambda: self.assertEqual(self.post("/api/apps/new/install", a)[0], 200)
        def wait(c):
            for _ in range(100):
                if c(j := job()): return j
                time.sleep(.1)
            self.fail(j)
        c = self.get("/api/check/new"); self.assertTrue(c["ok"] and c["setup"]); (self.t / "pk.mode").write_text("closed"); go(); j = wait(lambda j: (j.get("ask") or {}).get("window") == "closed"); self.assertTrue(j["ask"]["cmd"].startswith("sudo ") and j["ask"]["cmd"].endswith("/scripts/setup-device")); self.assertEqual((j["pct"], j["step"], j["steps"][0], len(j["steps"])), (0, 0, "Get the device ready", 5))
        self.assertEqual(self.post("/api/apps/new/stop")[0], 200); self.assertTrue(self.done()["stopped"]); (self.t / "pk.mode").write_text("none"); (self.t / "setup.broken").touch(); go(); wait(lambda j: (j.get("ask") or {}).get("window") == "none")
        subprocess.Popen(["sh", str(self.t / "ready")]); wait(lambda j: j.get("fixed") and j["step"] == 0); self.assertEqual(self.post("/api/apps/new/stop")[0], 409); j = self.done(); self.assertEqual((j["ok"], j["text"]), (False, "New was not installed. No internet"))
        (self.t / "setup.broken").unlink(); (self.t / "pk.mode").unlink(); go(); seen = []
        while not (j := job())["done"]: seen.append((j["step"], j["pct"])); time.sleep(.05)
        self.assertTrue(j["ok"], j); self.assertEqual(seen, sorted(seen)); self.assertLessEqual({0, 2, 3}, {x[0] for x in seen}); self.assertEqual(j["step"], 4); self.assertNotIn("12345678", json.dumps(j)); self.assertEqual(self.st()["new"], "running")

    def test_finds_the_install_files(self):
        """deck-package-4 as it was copied to the home folder, without its install.sh. The newest complete one counts."""
        sys.path.insert(0, str(ROOT)); import install, unittest.mock as m
        for n, age in (("deck-package", 100), ("deck-package-4", 50), ("deck-package-5", 10)):
            shutil.copytree(self.t / "package", self.t / "home" / n); d = self.t / "home" / n / "deck.tar"; d.touch(); os.utime(d, (time.time() - age,) * 2)
        next((self.t / "home/deck-package-5/blobs").iterdir()).unlink()
        with m.patch.dict(os.environ, {"HOME": str(self.t / "home")}): os.environ.pop("DECK_PACKAGE", None); f = install.Files(self.t / "data"); self.assertTrue(f.app("new")); self.assertEqual(f.dir.name, "deck-package-4"); self.assertGreater(f.size("new"), 0); self.assertIsNone(f.app("nothing"))

    def test_online(self):
        """No folder: everything from its public place. The connection breaks, and nothing is loaded twice."""
        t = self.t; (t / "package").rename(t / "package-away"); r = self.get("/api/check/new"); self.assertTrue(r["ok"], r); self.assertIn("45 to 120 minutes", next(x[2] for x in r["must"] if x[1] == "App files")); self.assertEqual(r["ask"][-1]["links"][0]["name"], "Maker's license")
        a = {"admin": "bob", "password": "12345678", "video": str(t / "v1")}; c, e = self.post("/api/apps/new/install", {"answers": a}); self.assertEqual(c, 400); self.assertIn("licenses", e["error"]); (t / "web/model.cut").write_text("2"); (t / "pull.broken").touch(); self.assertEqual(self.post("/api/apps/new/install", {"answers": a | {"license": "yes"}})[0], 200); seen, said = [], set()
        while not (j := self.get("/api/state")["job"])["done"]: seen.append((j["step"], j["pct"])); said.add(j["detail"]); time.sleep(.05)
        self.assertTrue(j["ok"], j); self.assertEqual(seen, sorted(seen)); self.assertTrue(any("The connection was lost" in x for x in said), said); self.assertTrue(any("Building new-engine: 2 of 3" in x for x in said), said); self.assertEqual(j["steps"][2], "Build the app on this device")
        self.assertEqual([int(x) for x in (t / "asked").read_text().split()], [0, 1500000, 2250000]); self.assertEqual((t / "new/models/m").stat().st_size, 3_000_000); self.assertEqual(self.st()["new"], "running"); p = (t / "pulled").read_text(); self.assertEqual((p.count("fromImage=maker.example%2Fbase&tag=sha256%3A"), p.count("repo=maker.example%2Fbase&tag=1")), (2, 1)); b = (t / "built").read_text(); self.assertIn("--build-arg A=1", b); self.assertIn(f"-f {t}/new.part/engine/Dockerfile {t}/new.part/engine", b)

    def test_online_goes_on(self):
        """No internet: it waits. The deck is ended in the middle: the page offers to go on, with what is there. A fault in the build is told. Stop takes all of it away."""
        t = self.t; (t / "package").rename(t / "package-away"); a = {"answers": {"admin": "bob", "password": "12345678", "video": str(t / "v1"), "license": "yes"}}; F = t / "facts.json"; f = F.read_text(); new = lambda: next(x for x in self.get("/api/state")["apps"] if x["id"] == "new")
        def wait(c):
            for _ in range(150):
                if c(j := self.get("/api/state")["job"]): return j
                time.sleep(.05)
            self.fail(j)
        (t / "web/model.off").touch(); self.post("/api/apps/new/install", a); F.write_text(f.replace('"net": true', '"net": false')); wait(lambda j: "No internet" in j["detail"]); self.p.kill(); self.p.wait(); F.write_text(f); (t / "web/model.off").unlink()
        self.p = subprocess.Popen(self.p.args, env=self.env, stdout=subprocess.DEVNULL); [time.sleep(.1) for _ in range(50) if not self.up()]; self.assertTrue(new()["begun"]); r = self.get("/api/check/new"); self.assertIn("goes on with what is here already", next(x[2] for x in r["must"] if x[1] == "App files")); (t / "asked").write_text(""); (t / "build.broken").touch()
        self.assertEqual(self.post("/api/apps/new/install", a)[0], 200); j = self.done(); self.assertEqual((j["ok"], j["text"]), (False, "New was not installed. new-engine could not be built. error: no such header")); self.assertGreater(int((t / "asked").read_text().split()[0]), 1000000)
        (t / "build.broken").unlink(); (t / "asked").write_text(""); self.post("/api/apps/new/install", a); wait(lambda j: j["step"] == 2); self.assertEqual((t / "asked").read_text(), ""); self.assertEqual(self.post("/api/apps/new/stop")[0], 200); self.assertTrue(self.done()["stopped"]); self.assertFalse((t / "new.part").exists()); self.assertFalse(new()["begun"]); self.assertIn("maker.example/base:1", (t / "removed").read_text())

    def test_install_beside_another(self):
        self.post("/api/apps/one/start"); self.done(); self.post("/api/apps/new/install", {"answers": {"admin": "bob", "password": "12345678", "video": str(self.t / "v2")}}); j = self.done(); self.assertTrue(j["ok"]); self.assertIn("Quit One", j["text"]); s = self.st(); self.assertEqual((s["one"], s["new"]), ("running", "off"))

    def test_install_stops_when_the_box_does_not_fit(self):
        F = self.t / "facts.json"; f = json.loads(F.read_text())
        for k, v, w in (("ram", 7.4, "Memory"), ("disk", 20, "Storage"), ("orin", False, "Device"), ("l4t", "35.4.1", "System"), ("l4t", "", "System"), ("gpu", False, "Graphics chip"), ("ports", [8090], "Ports")):
            F.write_text(json.dumps(f | {k: v})); r = self.get("/api/check/new"); self.assertEqual((r["ok"], [x[1] for x in r["must"] if x[0] == "no"]), (False, [w])); self.assertEqual(self.post("/api/apps/new/install")[0], 409)
        F.write_text(json.dumps(f | {"net": False})); r = self.get("/api/check/new"); self.assertTrue(r["ok"]); self.assertIn(["warn", "Internet", "Not connected. It works without"], r["more"])  # NVS records without internet since 0.12.2
        F.write_text(json.dumps(f)); b = next((self.t / "package/blobs").iterdir()); b.unlink(); self.assertIn("App files", [x[1] for x in self.get("/api/check/new")["must"]]); self.assertEqual(self.post("/api/apps/one/install")[0], 404); self.assertEqual(self.req("/api/check/nothing")[0], 404)

    def test_install_faults_and_stop(self):
        t, a = self.t, {"answers": {"admin": "bob", "password": "12345678", "video": str(self.t / "v1")}}; go = lambda: (self.post("/api/apps/new/install", a), self.done())[1]
        b = max((t / "package/blobs").iterdir(), key=lambda f: f.stat().st_size); raw = b.read_bytes(); b.write_bytes(b"x" + raw[1:]); j = go(); self.assertIn("damaged", j["text"]); self.assertEqual(self.st()["new"], "missing"); b.write_bytes(raw)
        (t / "load.broken").touch(); self.assertIn("no space left", go()["text"]); (t / "load.broken").unlink(); (t / "setup.broken").touch(); j = go(); self.assertIn("no light", j["text"]); self.assertEqual(self.st()["new"], "missing"); (t / "setup.broken").unlink()
        self.assertEqual(self.post("/api/apps/new/stop")[0], 409); self.post("/api/apps/new/install", a); time.sleep(.6); self.assertEqual(self.post("/api/apps/new/stop")[0], 200); j = self.done(); self.assertTrue(j.get("stopped"), j); self.assertFalse((t / "new.part").exists() or (t / "new").exists()); self.assertIn("new:1", (t / "removed").read_text())
        self.assertTrue(go()["ok"])  # and again, to the end

    def test_backup_counts_only_when_its_button_works(self):
        f = next(f for f in json.loads((ROOT / "shared/shared.json").read_text()) if f["name"] == "Backup of settings")["find"]["nvs"][0][1]
        self.assertIsNone(re.search(f, "<button disabled>Download backup</button>")); self.assertTrue(re.search(f, '<button id="dl">Download backup</button>'))

    def test_projects(self):
        r = self.get("/api/projects"); self.assertEqual(r["apps"], ["One", "Two", "Deck"]); self.assertEqual({x["s"] for f in r["shared"] for x in f["in"][:2]}, {"missing"}); self.assertEqual({f["name"]: f["in"][2]["s"] for f in r["shared"] if f["in"][2]["s"] != "no need"}, dict.fromkeys(("Same logo", "Device LEDs", "Device page", "About page", "License page", "Open source license", "Phone screen", "Click test"), "yes"))


class Get(unittest.TestCase):
    def test_get(self):
        """scripts/get: new, again, one that did not come from Git (the owner, 12-31), and it leaves unsaved work alone. systemctl is a pretend one."""
        with tempfile.TemporaryDirectory() as t:
            t = pathlib.Path(t); h = t / "h"; h.mkdir(); (t / "b").mkdir()
            for n in ("systemctl", "gio", "sudo"): (t / "b" / n).write_text(f"#!/bin/sh\necho {n} $* >> {t}/log\n"); (t / "b" / n).chmod(0o755)
            g = lambda *a, d=t / "src": subprocess.run(["git", "-c", "user.name=x", "-c", "user.email=x@example.invalid", *a], cwd=d, check=True, capture_output=True, text=True).stdout.strip()
            (t / "src").mkdir(); shutil.copytree(ROOT / "scripts", t / "src/scripts"); [shutil.copy(ROOT / n, t / "src") for n in ("server.py", "deck.json", ".gitignore")]; g("init", "-q", "-b", "main"); g("add", "."); g("commit", "-qm", "1")
            def get(): r = subprocess.run(["bash"], input=(ROOT / "scripts/get").read_text(), cwd="/", text=True, capture_output=True, env={"HOME": str(h), "PATH": f"{t}/b:/usr/bin:/bin", "DECK_REPO": str(t / "src")}); return r.returncode, r.stdout + r.stderr
            d = h / "deck"; c, o = get(); self.assertEqual(c, 0, o); self.assertIn("Installed: http://localhost:8080", o); self.assertIn("restart deck", (t / "log").read_text()); self.assertNotIn("sudo", (t / "log").read_text())
            (d / "data").mkdir(); (d / "data/x").write_text("mine"); (t / "src/new").write_text("2"); g("add", "."); g("commit", "-qm", "2"); c, o = get(); self.assertEqual(c, 0, o); self.assertTrue((d / "new").exists() and (d / "data/x").exists())
            g("commit", "-q", "--amend", "-m", "other history"); c, o = get(); self.assertEqual((c, g("rev-parse", "HEAD", d=d)), (0, g("rev-parse", "HEAD")), o)
            (d / "server.py").write_text("work"); c, o = get(); self.assertEqual((c, (d / "server.py").read_text()), (1, "work")); self.assertIn("not saved in Git", o); g("commit", "-qam", "own", d=d); c, o = get(); self.assertEqual(c, 1); self.assertIn("not on GitHub", o); self.assertEqual((d / "server.py").read_text(), "work")
            shutil.rmtree(d / ".git"); c, o = get(); self.assertEqual(c, 0, o); self.assertEqual((d / "data/x").read_text(), "mine"); self.assertTrue((d / ".git").exists()); self.assertEqual([(x / "server.py").read_text() for x in h.glob("deck-old-*")], ["work"])
            shutil.rmtree(d); d.mkdir(); (d / "photo").write_text("x"); c, o = get(); self.assertEqual(c, 1); self.assertIn("something else", o); self.assertTrue((d / "photo").exists())


class Update(unittest.TestCase):
    def test_update(self):
        """The button: a deck from GitHub sees the newer one and brings itself up to date, with a pretend GitHub and a pretend systemctl."""
        with tempfile.TemporaryDirectory() as t:
            t = pathlib.Path(t); env = os.environ | make(t / "x", WEB); src = t / "src"; h = t / "h"; h.mkdir(); L = subprocess.run(["git", "ls-files", "-co", "--exclude-standard"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.split("\n")
            for n in L:
                if n and (ROOT / n).is_file(): (src / n).parent.mkdir(parents=True, exist_ok=True); shutil.copy(ROOT / n, src / n)
            g = lambda d, *a: subprocess.run(["git", "-c", "user.name=x", "-c", "user.email=x@example.invalid", *a], cwd=d, check=True, capture_output=True, text=True).stdout.strip(); g(src, "init", "-q", "-b", "main"); g(src, "add", "."); g(src, "commit", "-qm", "1"); g(t, "clone", "-q", str(src), str(h / "deck"))
            for n in ("systemctl", "gio"): (t / "x/bin" / n).write_text(f"#!/bin/sh\necho {n} $* >> {t}/log\n"); (t / "x/bin" / n).chmod(0o755)
            env |= {"DECK_PORT": str(PORT), "HOME": str(h), "DECK_REPO": str(src)}; get = lambda: json.load(urllib.request.urlopen(f"http://127.0.0.1:{PORT}/api/state", timeout=5))["update"]
            def post():
                q = urllib.request.Request(f"http://127.0.0.1:{PORT}/api/update", b"{}", {"x-deck": "1"})
                try: return urllib.request.urlopen(q, timeout=5).status
                except urllib.error.HTTPError as e: return e.code
            def run(want):
                p = subprocess.Popen([sys.executable, str(h / "deck/server.py")], env=env, stdout=subprocess.DEVNULL)
                try:
                    for _ in range(60):
                        time.sleep(.1)
                        try: u = get()
                        except OSError: continue
                        if u["newer"]: break
                    self.assertEqual(u["newer"], want); c = post()
                    while (u := get())["busy"]: time.sleep(.1)
                    return c, u["error"]
                finally: p.terminate(); p.wait()
            self.assertEqual(run(False), (409, "")); (src / "more").write_text("2"); g(src, "add", "."); g(src, "commit", "-qm", "2"); self.assertEqual(run(True), (200, "")); self.assertTrue((h / "deck/more").exists()); self.assertIn("restart deck", (t / "log").read_text())
            (src / "more").write_text("3"); g(src, "commit", "-qam", "3"); (h / "deck/more").write_text("own work"); self.assertEqual(run(False), (409, "")); self.assertEqual((h / "deck/more").read_text(), "own work")


class Real(unittest.TestCase):
    def test_memory_of_nvs(self):
        """13 GB, as measured. A 16 GB device tells Linux 15.3 and passes; 8 and 12 do not."""
        sys.path.insert(0, str(ROOT)); import check
        lim = json.loads((ROOT / "apps/nvs/app.json").read_text())["limits"]; f = {"orin": True, "l4t": "36.4.4", "disk": 100, "cameras": 1}
        for seen, built, good in ((3.7, 4, False), (7.4, 8, False), (11.5, 12, False), (15.3, 16, True), (30.0, 32, True), (61.4, 64, True)): r = f | {"ram": seen}; self.assertEqual((check.size(r), check.fit(lim, r)[0]), (built, "" if good else "at least 13 GB of memory"))

    def test_descriptions(self):
        for f in (ROOT / "apps").glob("*/app.json"):
            j = json.loads(f.read_text())
            for k in ("name", "line", "about", "features", "color", "license", "tested", "shots"): self.assertIn(k, j, f)
            for s in j["shots"]: self.assertTrue((f.parent / s["file"]).is_file(), s)
            if "limits" in j:  # the card, the summary and the check say the same figures
                self.assertTrue(j["needs"]["memory"].startswith(f"{j['limits']['ram']} GB")); self.assertTrue(j["needs"]["storage"].startswith(f"{j['limits']['disk']} GB"))
            if "cli" in j:
                r = (f.parent / "README.md").read_text()  # the commands to install are those of its README, not our own
                self.assertTrue(any(x["cmd"] in r for x in j["scripts"]["steps"] if x["title"] == "Run its installer")); self.assertIn(j["cli"][0]["cmd"], r); self.assertFalse(re.search(j["process"], "vim live_vlm_webui.server")); self.assertTrue(re.search(j["process"], {"vlm": "/home/x/em_vlm/.venv/bin/python -u -m live_vlm_webui.server", "nanosam": "python3 -m webui.server --port 7860"}[f.parent.name]))
            if s := j.get("scripts"):
                self.assertTrue(s["load"] and s["time"]); self.assertTrue(all(x["title"] and x["text"].endswith(".") and x["cmd"] for x in [s["all"], *s["steps"]]))
                for x in [s["all"], *s["steps"]]: self.assertEqual(subprocess.run(["bash", "-n", "-c", x["cmd"]]).returncode, 0, x)
                self.assertEqual(s.get("images"), j.get("install", {}).get("images"))
            if "icon" in j: self.assertTrue((f.parent / j["icon"]).is_file())


if __name__ == "__main__": unittest.main()
