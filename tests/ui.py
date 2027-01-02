# Deck - Copyright (C) 2026 Conan Chang - SPDX-License-Identifier: AGPL-3.0-or-later
"""Presses everything on the page, with pretend apps. Started by tests/ui.sh."""
import asyncio, base64, functools, http.server, json, os, pathlib, subprocess, sys, threading, time, traceback, urllib.request
import websockets
sys.path.insert(0, str(pathlib.Path(__file__).parent)); from fake import docker, handler, make
OUT = pathlib.Path("/out"); T = pathlib.Path("/tmp/x"); URL = "http://127.0.0.1:8188/"


class P:
    n = 0; faults = []
    async def open(self):
        for _ in range(60):
            try: t = [x for x in json.load(urllib.request.urlopen("http://127.0.0.1:9344/json")) if x["type"] == "page"][0]; break
            except (OSError, IndexError): await asyncio.sleep(.3)
        self.ws = await websockets.connect(t["webSocketDebuggerUrl"], max_size=None); self.wait = {}; self.task = asyncio.create_task(self.read()); await self.c("Runtime.enable"); await self.c("Page.enable")
        # the page Device is a part with its own root (shared/device-page.js): the steps look into both
        await self.c("Page.addScriptToEvaluateOnNewDocument", source="const DP=()=>document.querySelector('device-page'),q1=s=>document.querySelector(s)||DP()?.shadowRoot.querySelector(s)||null,qa=s=>[...document.querySelectorAll(s),...(DP()?.shadowRoot.querySelectorAll(s)||[])];Object.defineProperty(window,'U',{get:()=>DP()?.p.M.U})")
    async def read(self):
        async for m in self.ws:
            m = json.loads(m)
            if m.get("id") in self.wait: self.wait.pop(m["id"]).set_result(m)
            elif m.get("method") == "Runtime.exceptionThrown": self.faults.append(json.dumps(m["params"])[:400])
    async def c(self, k, **a):
        self.n += 1; f = self.wait[self.n] = asyncio.get_running_loop().create_future(); await self.ws.send(json.dumps({"id": self.n, "method": k, "params": a})); r = await asyncio.wait_for(f, 20); assert "error" not in r, r; return r["result"]
    async def js(self, s):
        s = s.replace("document.querySelector(", "q1(").replace("document.querySelectorAll(", "qa("); r = await self.c("Runtime.evaluate", expression=s, awaitPromise=True, returnByValue=True); assert "exceptionDetails" not in r, s + str(r["exceptionDetails"])[:300]; return r["result"].get("value")
    async def until(self, s, sec=8):
        end = time.time() + sec
        while not await self.js(f"!!({s})"):
            assert time.time() < end, "waited for: " + s; await asyncio.sleep(.1)
    async def click(self, q):
        Q = json.dumps(q); await self.until(f"document.querySelector({Q})&&!document.querySelector({Q}).disabled"); b = await self.js(f"(()=>{{const e=document.querySelector({Q});e.scrollIntoView({{block:'center'}});const r=e.getBoundingClientRect(),x=r.x+r.width/2,y=r.y+r.height/2,h=(o=>o?.shadowRoot?o.shadowRoot.elementFromPoint(x,y):o)(document.elementFromPoint(x,y));return [x,y,e.contains(h)]}})()"); assert b[2], q + " is covered"
        for t in ("mousePressed", "mouseReleased"): await self.c("Input.dispatchMouseEvent", type=t, x=b[0], y=b[1], button="left", clickCount=1)
    async def text(self, q="#page"): return await self.js(f"document.querySelector({json.dumps(q)})?.innerText||''")
    async def size(self, w, h): await self.c("Emulation.setDeviceMetricsOverride", width=w, height=h, deviceScaleFactor=1, mobile=False); await asyncio.sleep(.3)
    async def shot(self, n): (OUT / (n + ".png")).write_bytes(base64.b64decode((await self.c("Page.captureScreenshot", format="png"))["data"]))


p = P(); STEPS = []
def step(n): return lambda f: STEPS.append((n, f)) or f
def ok(c, w="not as expected"): assert c, w
ST = "document.querySelector('[data-card={}] .st').className"
def is_(i, s): return f"document.querySelector('[data-card={i}] .st')?.className=='st {s}'"

@step("Apps: what is here, what is online, what is missing; nothing runs")
async def _():
    await p.until("document.querySelectorAll('[data-card]').length==6"); t = await p.text(); ok(all(x in t for x in ("My Apps", "Online", "Not Installed Yet"))); ok("<b>" not in await p.text("[data-card=one]"))
    ok(await p.js("[...document.querySelectorAll('.grid')][0].children[0].offsetHeight==[...document.querySelectorAll('.grid')][0].children[1].offsetHeight"), "cards of one row differ in height")

@step("The logo carries the name, large enough to read; the small icon of the tab has none")
async def _():
    ok(await p.js("(()=>{const i=document.querySelector('#home img');return i.complete&&i.naturalWidth>0&&i.offsetHeight>=60&&i.alt=='Deck'&&document.querySelector('#home').innerText.trim()==''})()")); ok(await p.js("Promise.all(['/logo.svg','/icon.svg'].map(u=>fetch(u).then(r=>r.text()))).then(t=>t[0].includes('aria-label=\"Deck\"')&&!t[1].includes('Deck'))"))

@step("Start: it says so, then Running with Open and Quit; every app is there once")
async def _():
    await p.click("[data-start=one]"); await p.until(is_("one", "starting")); ok("Starting One" in await p.text("#job")); ok(await p.js("document.querySelector('[data-start=two]').disabled")); await p.until(is_("one", "running"), 12); await p.until("document.querySelector('#job').innerText.includes('One is ready')"); ok(await p.js("document.querySelectorAll('#page h1,#page h3').length==6&&document.querySelectorAll('[data-open=one]').length==1&&document.querySelectorAll('[data-off=one]').length==1"), "an app is there twice"); ok(await p.js("(()=>{const a=document.querySelector('[data-card=one] .pic').getBoundingClientRect(),b=document.querySelector('[data-card=one] .pic img').getBoundingClientRect();return a.width==b.width&&a.height==b.height})()"), "a frame round the picture"); ok(await p.js("document.querySelector('[data-card=one] [data-open]').href") == "http://127.0.0.1:9/"); ok("Installed" in await p.text("[data-card=one]") and "Quit" in await p.text("[data-card=one]") and "Installed" not in await p.text("[data-card=web]") + await p.text("[data-card=three]")); await p.shot("running")

@step("Start another one: it asks. Cancel changes nothing; then One goes off and Two starts")
async def _():
    await p.click("[data-start=two]"); await p.until("document.querySelector('#ask').open"); ok("Quit One first?" == await p.text("#aq") and "One stops." in await p.text("#at")); await p.shot("ask"); await p.click("#an"); await asyncio.sleep(.5); ok(await p.js(is_("one", "running")))
    await p.click("[data-start=two]"); await p.until("document.querySelector('#ask').open"); await p.click("#ay"); await p.until(is_("one", "stopping")); await p.until(is_("two", "running") + "&&" + is_("one", "off"), 15)

@step("In a meeting it is not turned off, and it says why")
async def _():
    (T / "web/two.busy").write_text("live"); await p.click("[data-off=two]"); await p.until("document.querySelector('#ask').open"); await p.click("#ay"); await p.until("document.querySelector('#job').innerText.includes('A meeting is running')"); ok(await p.js(is_("two", "running"))); (T / "web/two.busy").unlink()

@step("Quit: Cancel changes nothing; then off, with a word about the memory")
async def _():
    await p.click("[data-off=two]"); await p.until("document.querySelector('#ask').open"); await p.click("#an"); await asyncio.sleep(.4); ok(await p.js(is_("two", "running"))); await p.click("[data-off=two]"); await p.until("document.querySelector('#ask').open"); await p.click("#ay"); await p.until(is_("two", "off"), 12); await p.until("document.querySelector('#job').innerText.includes('Two is closed')&&document.querySelector('#job').innerText.includes('emory')")

@step("A start that fails says why")
async def _(): (T / "one.broken").touch(); await p.click("[data-start=one]"); await p.until("document.querySelector('#job').innerText.includes('The model is missing')", 12); (T / "one.broken").unlink(); await p.until(is_("one", "off"))

@step("Page of an app: pictures, facts, back; a missing one has no Start; columns end at the same height")
async def _():
    await p.click("[data-card=one] [data-app]"); await p.until("document.querySelectorAll('[data-shot]').length==2"); ok("For tests <b>only</b>" in await p.text()); await p.click("[data-shot='1']"); await p.until("document.querySelector('.pic img').src.endsWith('b.svg')"); await asyncio.sleep(2.5); ok(await p.js("document.querySelector('.pic img').src.endsWith('b.svg')"), "the picture jumped back"); await p.shot("app")
    ok(await p.js("(()=>{const [a,b]=[...document.querySelector('.hero').children].map(x=>x.getBoundingClientRect());return a.top==b.top&&a.bottom==b.bottom})()")); await p.click("[data-go=apps].back"); await p.click("[data-card=three] .f [data-app]"); await p.until("document.querySelector('.hero h1')?.innerText=='Three'"); ok("Needs an installer" in await p.text() and not await p.js("document.querySelector('[data-start]')")); await p.click("#home"); await p.until("document.querySelectorAll('[data-card]').length==6")

@step("Page of an app: one memory figure, the same as on its card; a link to the source only when everybody can open it")
async def _():
    await p.js("location.hash='app/one'"); await p.until("document.body.innerText.includes('13 GB needed')&&document.body.innerText.includes('Source on GitHub')"); await p.js("location.hash='app/two'"); await p.until("document.querySelector('h1').innerText=='Two'"); ok(not await p.js("document.body.innerText.includes('Source on GitHub')"), "a link that others cannot open"); await p.js("location.hash='apps'"); await p.until("document.querySelector('[data-card=one]')")

@step("App of the terminal: the check, then Install Scripts, with Copy; its README without foreign code; then How to Start, then Open")
async def _():
    await p.click("[data-card=term] .f [data-inst]"); await p.until("document.querySelector('#ask').open"); ok("no ONVIF camera" in await p.text("#at")); await p.click("#ay"); await p.until("document.querySelector('#sum')&&document.querySelector('#put').innerText=='Install Scripts'"); t = await p.text(); ok("It loads about 7 GB" in t and "Docker" not in t, t); await p.click("#put"); await p.until("location.hash=='#scripts/term'&&document.querySelector('#steps')"); t = await p.text(); ok(all(x in t for x in ("Install Term", "Everything with one command", "Quit One first.", "1. Load <b>it</b>", "2. Run it", "Ctrl+Alt+T")), t); await p.shot("scripts-term")
    await p.js("window.got='';Object.defineProperty(navigator,'clipboard',{value:{writeText:async t=>{got=t}},configurable:true})"); await p.click("#all [data-copy]"); await p.until("got=='git clone x && ./install.sh'&&document.querySelector('#all [data-copy]').innerText=='Copied'")
    await p.js("Object.defineProperty(navigator,'clipboard',{value:undefined,configurable:true});document.addEventListener('copy',()=>{got=getSelection().toString()||document.activeElement.value},{once:true})"); await p.click("#steps [data-copy]"); await p.until("got=='git clone x\\ncd \"x\"'")
    (T / "term-here").touch(); await p.until("document.querySelector('h1').innerText=='Term is installed'"); await p.click("[data-app=term]"); await p.until("document.querySelector('.md details')"); ok("Made from a part of others." in await p.text("#lic") and await p.js("document.querySelector('#lic a').href=='https://github.com/x/y'&&document.querySelector('#lic').offsetTop<document.querySelector('#readme').offsetTop"), "the License part stands before the README"); t = await p.text("#cli"); ok(all(x in t for x in ("Run It in a Terminal", "term bg", "Quit One first.", "Ctrl+C")), t); ok(not await p.js("document.querySelector('.md img')") and "<img" in await p.text(".md"), "foreign code in the README")
    ok(await p.js("(()=>{const q=s=>document.querySelector('.md '+s),a=[...document.querySelectorAll('.md a')].map(x=>x.href);return a[0]=='https://example.invalid/r/blob/main/MORE.md'&&a[1].startsWith('https://example.invalid/')&&q('b').innerText=='bold'&&q('pre').innerText.includes('# <b>')&&q('li code').innerText=='a*b*c'&&q('ul ul li').innerText=='in it'&&q('td').innerText=='1'&&q('summary code').innerText=='it'&&q('details').textContent.includes('<ip>')&&document.querySelector('[download]').getAttribute('href')=='/readme/term'})()"), "the README is not drawn as written")
    await p.js("document.addEventListener('copy',()=>{got=getSelection().toString()||document.activeElement.value},{once:true})"); await p.click("#cli [data-copy]"); await p.until("got=='term bg'"); await p.shot("terminal")
    await p.click("[data-go=apps].back"); await p.until("document.querySelector('[data-card=term]').innerText.includes('How to Start')"); (T / "term.on").touch(); await p.until("document.querySelector('[data-open=term]')"); ok("Quit" not in await p.text("[data-card=term]")); (T / "term.on").unlink(); (T / "term-here").unlink(); await p.until("document.querySelector('[data-card=term] [data-inst]')")

@step("Install Scripts: without Docker the script adds it; nothing is installed from the page; half an install is not 'Installed'")
async def _():
    f = T / "facts.json"; a = f.read_text(); f.write_text(a.replace('"docker": "nvidia"', '"docker": ""')); (T / "new.part").mkdir(); await p.js("location.hash='install/new'"); await p.until("document.querySelector('#put')?.innerText=='Install Scripts'"); t = await p.text(); ok("1 added by the script" in t and "The script adds it" in t and "Old files" in t and "Your choices" not in t, t); await p.shot("scripts-check"); f.write_text(a); (T / "new.part").rmdir()
    ok(await p.js("fetch('/api/apps/new/install',{method:'POST',headers:{'x-deck':'1'},body:'{}'}).then(r=>r.status)") == 404); (T / "unbuilt").touch(); (T / "new/scripts").mkdir(parents=True); (T / "new/scripts/x").write_text((T / "new-x").read_text()); (T / "new/scripts/x").chmod(0o755); await p.click("#put"); await p.until("document.querySelector('#steps')"); await p.click("#other summary"); await asyncio.sleep(2.5); ok(await p.js("document.querySelector('#other').open") and "get-new-github" in await p.text("#other"), "the second line closes by itself"); ok("Install New" == await p.text("h1"), "installed before it was built"); (T / "unbuilt").unlink(); await p.until("document.querySelector('h1').innerText=='New is installed'&&document.querySelector('[data-start=new]')", 12)
    (T / "new").rename(T / "new-0"); await p.until("document.querySelector('#steps')"); f.write_text(json.dumps(json.loads(a) | {"ram": 7.4})); await p.js("location.hash='install/new'"); await p.until("document.querySelector('#sum.no')&&document.querySelector('#put').disabled"); f.write_text(a)

@step("Device: live figures, the settings, both LEDs; boxes of one row are equally high")
async def _():
    await p.click("nav [data-go=device]"); await p.until("document.querySelector('#led')&&document.querySelector('#set').innerText.includes('Self-recovery')"); await p.until("document.querySelector('#about').innerText.includes('It is able to run New and Term')"); t = await p.text("#live"); ok(all(x in t for x in ("Processor", "GPU", "Memory", "Storage", "Temperature"))); t = await p.text("#set"); ok(all(x in t for x in ("LEDs", "Running since", "Network", "Power used") if x != "Power used"), t)
    for k, w, f in (("box", "system", "sys-led/brightness"), ("wifi", "Wi-Fi", "wlan-led/link")):
        for v, t in ((0, "off"), (1, "on")): await p.click(f"[data-led={k}{v}]"); await p.until(f"document.querySelector('#job').innerText=='The {w} LED is {t}'&&document.querySelector('[data-led={k}{v}]').getAttribute('aria-pressed')=='true'"); ok((T / "leds" / f).read_text().strip() == str(v))
    ok(await p.js("(()=>{const b=[...document.querySelectorAll('.two>.box')].map(x=>x.offsetHeight),l=[...document.querySelectorAll('.five>.box')].map(x=>x.offsetHeight);return l.length==5&&new Set(l).size==1&&b[0]==b[1]&&b[2]==b[3]})()"))

@step("Device: the usage chart: 1 h, 24 h, 7 days, the moving average, the pointer; it stays while the figures change")
async def _():
    for h in (168, 24, 1): await p.click(f"[data-hours='{h}']"); await p.until(f"U.hours=={h}&&document.querySelectorAll('#charts path').length>=4&&document.querySelector('[data-hours=\"{h}\"]').getAttribute('aria-pressed')=='true'")
    for v, n in ((0, 4), (3, 5)): await p.js(f"(()=>{{const s=document.querySelector('#ma');s.value='{v}';s.dispatchEvent(new Event('change'))}})()"); await p.until(f"U.ma=={v}&&document.querySelectorAll('#charts path').length=={n}")
    ok(await p.js("[...document.querySelectorAll('#charts path')].every(x=>x.getAttribute('d').includes('L'))"), "a line is empty"); b = await p.js("(()=>{const e=document.querySelector('#charts rect:not(.nd)');e.scrollIntoView({block:'center'});const r=e.getBoundingClientRect();return [r.x+r.width*.9,r.y+r.height/2]})()"); await p.c("Input.dispatchMouseEvent", type="mouseMoved", x=b[0], y=b[1]); await p.until("!document.querySelector('#tip').hidden"); t = await p.text("#tip"); ok(all(x in t for x in ("Processor", "GPU, 3 h average", "°C")), t)
    await asyncio.sleep(2.5); ok(not await p.js("document.querySelector('#tip').hidden"), "the figures vanish while they are read"); await p.shot("chart-hover"); await p.c("Input.dispatchMouseEvent", type="mouseMoved", x=5, y=300); await p.until("document.querySelector('#tip').hidden"); await p.js("scrollTo(0,0)"); await p.shot("device")

@step("Device: the chart says where it has no figures")
async def _():
    import sqlite3
    with sqlite3.connect(T / "data/usage.db") as d: n = int(time.time()); d.executemany("INSERT OR REPLACE INTO usage VALUES(?,?,?,?,?)", [(n - h * 360, None if h > 300 else 30, 50, 60, 60) for h in range(1600, 100, -1) if not 700 < h < 1100])
    await p.click("[data-hours='168']"); await p.until("U.hours==168&&document.querySelectorAll('#charts rect.nd').length>=2"); t = await p.text("#charts"); ok("Processor: no data before" in t and "No data" in t and "GPU: no data" not in t, t); await p.js("scrollTo(0,350)"); await p.shot("no-data"); await p.js("scrollTo(0,0)"); await p.click("[data-hours='1']"); await p.until("U.hours==1&&!document.querySelector('p.nd')")

@step("Device: All normal, or the problem by its name, also in the bar at the top; what fills the disk")
async def _():
    await p.js("location.hash='device'"); await p.until("document.querySelector('#ok').innerText.includes('All normal')&&!document.querySelector('.alarm')"); await p.until("document.querySelectorAll('#disks li').length>1", 15); t = await p.text("#disks"); ok(all(x in t for x in ("What Fills the Disk", "System disk", "Programs of the apps", "1.5 GB", "free of")), t)
    ok(await p.js("[...document.querySelectorAll('.segs')].every(e=>[...e.children].reduce((s,x)=>s+x.offsetWidth,0)<=e.offsetWidth+1)"), "the bar is longer than the disk"); (T / "docker.broken").touch(); await p.js("location.hash='apps'"); await p.until("document.querySelector('.alarm')"); await p.click(".alarm"); await p.until("document.querySelector('#ok').innerText.includes('Docker does not answer')"); ok("Problem found" in await p.text("#ok") and "All normal" not in await p.text("#ok")); await p.shot("problem")
    await p.size(390, 700); await asyncio.sleep(.4); ok(await p.js("document.documentElement.scrollWidth<=innerWidth&&document.querySelector('.alarm').offsetWidth>0"), "the alarm does not fit a phone"); await p.shot("phone-problem"); await p.size(1440, 900); (T / "docker.broken").unlink(); await p.until("document.querySelector('#ok').innerText.includes('All normal')&&!document.querySelector('.alarm')")

@step("Device: System Alerts lists each alert with its time, a power peak is one of them; More opens the page with all, Back leads to Device")
async def _():
    import sqlite3
    N = int(time.time()); await p.js("location.hash='device'"); await p.until("document.querySelector('#alerts .al')&&document.querySelector('#alerts').innerText.includes('Docker does not answer')"); (T / "oc/oc3_event_cnt").write_text("62\n"); await p.until("document.querySelector('.alarm')&&document.querySelector('#ok').innerText.includes('The power limit was reached 12 times')")
    with sqlite3.connect(T / "data/usage.db", timeout=10) as d: d.executemany("INSERT INTO alerts(start,end,kind,text,n,apps) VALUES(?,?,?,?,0,'')", [(N - h * 7000, N - h * 7000 + 900, f"t{h}", x) for h, x in enumerate(("The device is too hot, 86 °C", "The memory is almost full, 97 % are in use", "The disk at /media/video is missing", "One: its page does not work", "The system disk is almost full, 9 GB are free", "MeetBox is running, but no microphone is connected"), 1)])
    await p.js("DP().refresh()"); await p.until("document.querySelector('#more').innerText=='More… (8)'"); t = await p.text("#alerts"); ok(await p.js("document.querySelectorAll('#alerts tr').length==6") and "Since" in t and "The power limit was reached 12 times" in t and "watches" not in t, t); await p.js("document.querySelector('#alerts').scrollIntoView({block:'center'})"); await p.shot("alerts"); await p.click("#more"); await p.until("document.querySelector('#allal tr')&&scrollY==0"); t = await p.text("#allal"); ok(await p.js("document.querySelectorAll('#allal tr').length==9&&document.querySelector('nav [data-go=device]').getAttribute('aria-current')=='page'") and "What is watched" in t and "62 power peaks" in t, t); await asyncio.sleep(3); ok(await p.js("document.querySelectorAll('#allal tr').length==9")); await p.shot("alerts-all")
    await p.size(390, 700); await asyncio.sleep(.3); ok(await p.js("document.documentElement.scrollWidth<=innerWidth"), "the alerts do not fit a phone"); await p.shot("phone-alerts"); await p.size(1440, 900); await p.click(".back"); await p.until("document.querySelector('#alerts .al')&&location.hash=='#device'"); ok(await p.js("document.querySelectorAll('#alerts tr').length==6"))
    with sqlite3.connect(T / "data/usage.db", timeout=10) as d: d.execute("DELETE FROM peaks"); d.execute("DELETE FROM alerts WHERE kind!='begin'")
    await p.until("document.querySelector('#ok').innerText.includes('All normal')"); await p.js("DP().refresh()"); await p.until("document.querySelector('#alerts').innerText.includes('None so far')"); await p.js("scrollTo(0,0)")

@step("The shared Device page inside another app, which listens to nothing: it changes its view and shows its messages itself; without leds no switch")
async def _():
    await p.js("location.hash='about'"); await p.until("!DP()"); await p.js("(()=>{const d=document.createElement('div');d.id='other';for(const n of ['view','notice'])d.addEventListener(n,e=>e.stopPropagation());d.innerHTML='<style>button{color:lime}</style><device-page></device-page>';document.body.append(d)})()")
    await p.until("document.querySelector('#led')&&document.querySelector('#more')"); ok(not await p.js("!!document.querySelector('[data-led]')")); await p.js("DP().setAttribute('leds','')"); await p.until("document.querySelector('[data-led=box0]')"); await p.js("document.querySelector('[data-led=box0]').click()"); await p.until("document.querySelector('#note').innerText=='The system LED is off'"); await p.js("document.querySelector('[data-led=box1]').click()"); await p.until("document.querySelector('#note').innerText=='The system LED is on'")
    await p.js("document.querySelector('#more').click()"); await p.until("document.querySelector('#allal .wa')&&location.hash=='#about'"); await p.js("DP().shadowRoot.querySelector('.back').click()"); await p.until("document.querySelector('#live .box')"); await p.js("document.getElementById('other').remove()")

@step("The shared page is made a second time while the first still waits for the usage: the chart comes at once (found by NVS)")
async def _():
    await p.js("location.hash='about'"); await p.until("!DP()"); await p.js("""(()=>{const d=document.createElement('div');d.id='other';document.body.append(d);window.asked=0;const add=()=>{const e=document.createElement('device-page');e.fetch=async(u,o)=>{if(u.includes('usage')){window.asked++;await new Promise(f=>setTimeout(f,1200))}return fetch(u,o)};d.replaceChildren(e)};add();const p=DP().p;p.M.U=null;p.M.at={};window.asked=0;p.tick();setTimeout(add,300)})()"""); await asyncio.sleep(.6); await p.until("qa('#charts path').length>=3", 4); ok(await p.js("window.asked") == 1, "asked twice"); await p.js("document.getElementById('other').remove()")

@step("Projects: Check GitHub, shared features")
async def _(): await p.click("nav [data-go=projects]"); await p.until("document.querySelectorAll('#sh tr').length>10"); await p.click("#git"); await p.until("document.querySelector('#job').innerText=='Checked'", 20); ok("Missing" in await p.text("#sh")); await p.shot("projects")

@step("About: what it is, who can open it, the version; README and License have their own page and a way back")
async def _():
    await p.click("nav [data-go=about]"); await p.until("document.querySelector('#abt')"); t = await p.text(); ok(all(x in t for x in ("Use case", "Features", "Who Can Open It", "This version", "0.1.0")), t); ok(await p.js("(b=>b[0].offsetHeight==b[1].offsetHeight)(document.querySelectorAll('#abt>.box'))")); await p.shot("about")
    await p.click("[data-go=license]"); await p.until("document.querySelector('.lic')?.textContent.includes('AFFERO')"); t = await p.text(); ok(all(x in t for x in ("Conan Chang", "without any warranty", "github.com/ConanChang728/deck", "Parts From Others", "Apache License 2.0", "Python", "NVIDIA")) and "Licence" not in t, t); ok(await p.js("document.querySelector('nav [data-go=about]').getAttribute('aria-current')=='page'"))
    await p.shot("license"); await p.click("summary"); await asyncio.sleep(2.5); ok(await p.js("document.querySelector('details').open"), "the text closes by itself"); await p.shot("license-text"); await p.click(".back"); await p.until("document.querySelector('#abt')")
    await p.click("[data-go=readme]"); await p.until("document.querySelector('.md h3')"); ok("One page for the apps" in await p.text(".md")); await p.shot("readme"); await p.click(".back"); await p.until("document.querySelector('#abt')")

@step("From here on with the one-click install, which is switched off in deck.json")
async def _(): global S; S.terminate(); S.wait(); S = serve("1"); await p.js("location.hash='apps'"); await p.until("S.deck.one_click", 15)

@step("Install: needs on the card of the app, the check, the choices; a wrong password twice is told")
async def _():
    await p.js("location.hash='apps'"); await p.until("document.querySelector('[data-card=new]')"); t = await p.text("[data-card=new]"); ok(all(x in t for x in ("Min. hardware requirements", "Accessory", "Jetson Orin", "16 GB", "40 GB", "Microphone", "Not installed", "Install"))); await p.shot("needs")
    ok(await p.js("(()=>{const b=[...document.querySelectorAll('.grid')].at(-1).children;return b[0].offsetHeight==b[1].offsetHeight})()"), "cards of one row differ in height"); ok(await p.js("(()=>{const f=document.querySelector('[data-card=new] .f').getBoundingClientRect(),n=document.querySelector('[data-card=new] .need').getBoundingClientRect();return Math.abs(f.top-n.bottom)<6})()"), "the requirements do not stand at the bottom")
    await p.click("[data-card=new] [data-inst]"); await p.until("document.querySelector('#ask').open"); t = await p.text("#ask"); ok(all(x in t for x in ("Install New?", "Jetson Orin NX with 16 GB", "no USB microphone has been detected yet", "Yes", "Cancel")), t); await p.shot("reminder"); await p.click("#an"); await asyncio.sleep(.4); ok(await p.js("location.hash=='#apps'"), "Cancel went on")
    await p.click("[data-card=new] [data-inst]"); await p.until("document.querySelector('#ask').open"); await p.click("#ay"); await p.until("document.querySelector('#sum')"); t = await p.text(); ok(all(x in t for x in ("Can this device run New?", "1 warning", "Must pass", "None found", "Your choices", "At least 8")), t); await p.shot("check")
    await p.js("document.querySelector('#q-admin').value='bob';document.querySelector('#q-password').value='12345678';document.querySelector('#q-password-2').value='1234567x'"); await asyncio.sleep(2.5); ok(await p.js("document.querySelector('#q-admin').value") == "bob", "what was typed is gone"); await p.click("#put"); await p.until("document.querySelector('#job').innerText.includes('passwords differ')")

@step("Install: Stop puts everything back, then again to the end, with a bar that only grows")
async def _():
    await p.js("document.querySelector('#q-password-2').value='12345678'"); await p.click("#put"); await p.until("document.querySelector('.pc')"); await p.click("[data-stop=new]"); await p.until("document.querySelector('#ask').open"); await p.click("#ay"); await p.until("document.querySelector('.sum')?.innerText.includes('was not installed')", 12); await p.until("document.querySelector('#q-admin')", 12)
    await p.js("document.querySelector('#q-password').value=document.querySelector('#q-password-2').value='12345678'"); await p.click("#put"); await p.until("document.querySelector('.pc')"); await p.shot("installing"); await p.click("#page [data-go=apps]"); await p.until("document.querySelector('[data-card=new] .pc')"); await p.shot("installing-card"); await p.click("[data-card=new] .f [data-inst]"); last = 0
    while await p.js("!!document.querySelector('.pc')"): n = int((await p.js("document.querySelector('.pc')?.innerText") or "100").split()[0]); ok(n >= last, "the bar went back"); last = n; await asyncio.sleep(.2)
    await p.until("document.querySelector('h1').innerText=='New is installed and ready'"); ok("Wait a little." in await p.text() and await p.js("document.querySelector('[data-open=new]').href") == "http://127.0.0.1:8189/" and "On other devices of your network: http://127.0.0.1:8189/" in await p.text()); await p.shot("installed"); await p.click("[data-off=new]"); await p.until("document.querySelector('#ask').open"); await p.click("#ay"); await p.until("document.querySelector('#job').innerText.includes('New is closed')", 12)

@step("Install on a device without Docker: one click, the device asks for the password or shows the command, then it goes on by itself")
async def _():
    f = T / "facts.json"; f.write_text(f.read_text().replace('"docker": "nvidia"', '"docker": ""')); (T / "pk.mode").write_text("none"); (T / "new").rename(T / "new-1"); await p.js("location.hash='apps'"); await p.until("document.querySelector('[data-card=new] [data-inst]')"); await p.js("location.hash='install/new'"); await p.until("document.querySelector('#q-password')", 15); t = await p.text(); ok("1 added by Install" in t and "Install adds it" in t and "Docker (the program that New runs in)" in t, t); await p.shot("without-docker")
    await p.js("document.querySelector('#q-password').value=document.querySelector('#q-password-2').value='12345678'"); await p.click("#put"); await p.until("document.querySelector('#pw')?.innerText.includes('could not open')"); (T / "pk.mode").write_text("closed"); await p.click("#pwa"); await p.until("document.querySelector('#pw').innerText.includes('was closed')"); ok("terminal" not in await p.text("#pw"), "a command as the normal way"); await p.shot("password"); await p.click("#way summary"); ok("scripts/setup-device" in await p.text("#pw")); subprocess.Popen(["sh", str(T / "ready")]); await p.until("!document.querySelector('#pw')&&document.querySelector('#page').innerText.includes('Loading Docker')"); ok(not await p.js("document.querySelector('[data-stop]')"), "Stop in the middle of the setup"); await p.until("document.querySelector('h1').innerText=='New is installed and ready'", 40)
    await p.click("[data-off=new]"); await p.until("document.querySelector('#ask').open"); await p.click("#ay"); await p.js("location.hash='apps'"); await p.until(is_("new", "off"), 15)

@step("Install without a folder: the licenses first, then it loads and builds by itself")
async def _():
    (T / "new").rename(T / "new-2"); (T / "package").rename(T / "package-away"); await p.js("location.hash='install/new'"); await p.until("document.querySelector('#q-license')", 15); t = await p.text(); ok("App files" in t and "45 to 120 minutes" in t and "Maker's license" in t and "Install files" not in t, t); await p.js("document.querySelector('#q-license').scrollIntoView()"); await p.shot("online-check")
    await p.js("document.querySelector('#q-password').value=document.querySelector('#q-password-2').value='12345678'"); await p.click("#put"); await p.until("document.querySelector('#job').innerText.includes('accept the licenses')"); (T / "web/model.off").touch(); await p.click("#q-license"); await p.click("#put"); await p.until("document.querySelector('#page').innerText.includes('The connection was lost')"); (T / "web/model.off").unlink(); await p.until("document.querySelector('#page').innerText.includes('Building new-engine')", 15); await p.shot("online-building"); await p.until("document.querySelector('h1').innerText=='New is installed and ready'", 40)
    (T / "package-away").rename(T / "package"); await p.click("[data-off=new]"); await p.until("document.querySelector('#ask').open"); await p.click("#ay"); await p.js("location.hash='apps'"); await p.until(is_("new", "off"), 15)

@step("Install: the page opens but the recorder does not work: it says so, and not 'ready'")
async def _():
    (T / "new").rename(T / "gone0"); (T / "part.broken").touch(); await p.js("location.hash='apps'"); await p.until("document.querySelector('[data-card=new] [data-inst]')"); await p.click("[data-card=new] [data-inst]"); await p.until("document.querySelector('#ask').open"); await p.click("#ay"); await p.until("document.querySelector('#q-admin')")
    await p.js("document.querySelector('#q-password').value=document.querySelector('#q-password-2').value='12345678'"); await p.click("#put"); await p.until("document.querySelector('h1')?.innerText=='New is installed, but not all of it works yet'", 40); ok("Not working yet: Recorder" in await p.text()); await p.shot("not-all"); await p.js("location.hash='apps'"); await p.until("document.querySelector('[data-card=new]')?.innerText.includes('Not working yet: Recorder')")
    (T / "part.broken").unlink(); (T / "web/new.part").write_text("ok"); await p.until("!document.querySelector('[data-card=new]').innerText.includes('Not working yet')"); await p.click("[data-off=new]"); await p.until("document.querySelector('#ask').open"); await p.click("#ay"); await p.until(is_("new", "off"), 12)

@step("Install: a device that does not fit gets the reason and no Install")
async def _():
    f = T / "facts.json"; a = f.read_text(); f.write_text(json.dumps(json.loads(a) | {"ram": 7.4})); (T / "new").rename(T / "gone"); await p.js("location.hash='apps'"); await p.until("document.querySelector('[data-card=new] [data-inst]')"); await p.js("Tt=0"); await p.click("[data-card=new] [data-inst]"); await p.until("document.querySelector('#ask').open"); ok("New does not fit this device" == await p.text("#aq") and "which needs at least 16 GB of memory" in await p.text("#at")); await p.shot("reminder-no"); await p.click("#an"); await p.js("location.hash='install/new'"); await p.until("document.querySelector('#sum.no')"); ok("8 GB in the device, 16 GB needed" in await p.text() and await p.js("document.querySelector('#put').disabled")); await p.shot("not-supported"); f.write_text(a); await p.click("#again"); await p.until("document.querySelector('#sum')&&!document.querySelector('#sum.no')")

@step("The address of a page works after a reload; a wrong one opens Apps")
async def _():
    for h, q in (("#device", "#led"), ("#alerts", "#allal .wa"), ("#box", "#led"), ("#app/two", ".back"), ("#nonsense", "[data-card]"), ("#app/nothing", "h1")): await p.c("Page.navigate", url="about:blank"); await p.c("Page.navigate", url=URL + h); await p.until(f"document.querySelector('{q}')")

@step("The banner stays; no sideways scrolling on a phone")
async def _():
    await p.size(390, 700)
    for h in ("apps", "app/one", "app/term", "install/new", "scripts/term", "device", "projects", "about", "license", "readme"): await p.js(f"location.hash='{h}'"); await asyncio.sleep(.7); ok(await p.js("document.documentElement.scrollWidth<=innerWidth"), h + " scrolls sideways"); await p.js("scrollTo(0,9999)"); ok(await p.js("document.querySelector('#top').getBoundingClientRect().top==0")); await p.js("scrollTo(0,0)"); await p.shot("phone-" + h.replace("/", "-"))
    await p.size(1440, 900)

@step("Update: the button is there only when there is something newer")
async def _():
    ok(not await p.js("document.querySelector('#up')")); await p.js("window.api0=api;api=async(m,u,b)=>{const r=await api0(m,u,b);if(u=='/api/state')r.update.newer=true;return r};1"); await p.until("document.querySelector('#up')"); await p.shot("update"); await p.click("#up"); await p.until("document.querySelector('#ask').open"); ok("your settings stay" in await p.text("#ask")); await p.click("#an"); await p.js("api=api0;1"); await p.until("!document.querySelector('#up')")

@step("The deck stops: the page says so, and it goes on by itself")
async def _():
    global S; await p.js("location.hash='apps'"); S.terminate(); S.wait(); await p.until("document.querySelector('#job').innerText.includes('does not answer')&&!document.querySelector('#job').hidden", 15); S = serve(); await p.until("document.querySelector('#job').hidden", 10)


ENV = os.environ | make(T, 8189) | {"DECK_PORT": "8188"}
def serve(one="0"): return subprocess.Popen([sys.executable, "/deck/server.py"], env=ENV | {"DECK_ONE_CLICK": one})
S = serve()
async def main():
    docker(T); w = http.server.ThreadingHTTPServer(("127.0.0.1", 8189), handler(T)); threading.Thread(target=w.serve_forever, daemon=True).start()
    await p.open(); await p.size(1440, 900); await p.c("Page.navigate", url=URL); bad = 0
    for i, (n, f) in enumerate(STEPS):
        try: await f(); print("PASS ", n, flush=True)
        except Exception as e: bad += 1; print("FAIL ", n, "|", type(e).__name__, str(e)[:300], await p.js("JSON.stringify(S.trouble)"), flush=True); await p.shot(f"fault-{i}"); await p.js("document.querySelector('#ask').close();location.hash='apps'"); await asyncio.sleep(.5)
    for f in p.faults: bad += 1; print("FAULT", f)
    print(f"{len(STEPS)} steps, {bad} failed"); S.terminate(); sys.exit(bad > 0)
asyncio.run(main())
