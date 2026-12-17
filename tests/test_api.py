import urllib.parse, json, os, shutil, signal, subprocess, sys, tempfile, time, urllib.request, urllib.error, secrets, http.client
import tempfile
HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.join(HERE, "..", "server", "bibleshow.py")
FX = os.path.join(HERE, "fixtures-generate")
TMP = tempfile.gettempdir()
sys.path.insert(0, HERE)
NAMES = None
import importlib.util
os.environ["SCRIPTORA_DATA"] = tempfile.mkdtemp()
spec = importlib.util.spec_from_file_location("bs0", APP); bs0 = importlib.util.module_from_spec(spec); spec.loader.exec_module(bs0)
CODES, BN = bs0.CODES, bs0.NAMES
os.makedirs(FX, exist_ok=True)

import fixtures; fixtures.build(FX, CODES, BN)

RES = []
def ok(name, cond, extra=""):
    RES.append(bool(cond)); print(("OK   " if cond else "FAIL ") + name + ((" — " + str(extra)) if extra and not cond else ""))

class Srv:
    def __init__(self, data=None, port=8801, script=APP, env=None, home=None):
        e = dict(os.environ); e.pop("BIBLE_FILE", None); e.pop("SCRIPTORA_DATA", None); e.pop("BIBLESHOW_DATA", None)
        if data: e["SCRIPTORA_DATA"] = data
        if home: e["HOME"] = home
        e.update(env or {}); e["PORT"] = str(port); self.port = port; self.data = data
        self.p = subprocess.Popen([sys.executable, script, "--no-tui"], env=e, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd=os.path.dirname(script))
        for _ in range(80):
            try: urllib.request.urlopen("http://127.0.0.1:%d/api/info" % port, timeout=1).read(); return
            except Exception: time.sleep(0.15)
        raise RuntimeError("serverul nu a pornit")
    def stop(self): self.p.terminate(); self.p.wait(5)
    def get(self, path):
        try: return json.loads(urllib.request.urlopen("http://127.0.0.1:%d%s" % (self.port, urllib.parse.quote(path, safe="/?=&")), timeout=5).read())
        except urllib.error.HTTPError as e: return json.loads(e.read())
    def post(self, path, obj=None):
        req = urllib.request.Request("http://127.0.0.1:%d%s" % (self.port, path), data=json.dumps(obj or {}).encode(), headers={"Content-Type": "application/json"})
        try: return json.loads(urllib.request.urlopen(req, timeout=5).read())
        except urllib.error.HTTPError as e: return json.loads(e.read())
    def upload(self, path, name=None):
        b = "----sc" + secrets.token_hex(6); name = name or os.path.basename(path)
        body = ('--%s\r\nContent-Disposition: form-data; name="file"; filename="%s"\r\nContent-Type: application/octet-stream\r\n\r\n' % (b, name)).encode() + open(path, "rb").read() + ("\r\n--%s--\r\n" % b).encode()
        req = urllib.request.Request("http://127.0.0.1:%d/api/bible/stage" % self.port, data=body, headers={"Content-Type": "multipart/form-data; boundary=" + b})
        try: return json.loads(urllib.request.urlopen(req, timeout=20).read())
        except urllib.error.HTTPError as e: return json.loads(e.read())
    def imp(self, path, activate=True):
        s = self.upload(path); return s, (self.post("/api/bible/commit", {"token": s["token"], "activate": activate}) if s.get("ok") else None)

D = tempfile.mkdtemp(prefix="scdata-"); s = Srv(D)
ok("TUI + server: 24 de tranziții, setările transition/fade în TUI", len(bs0.TRANSITIONS) == 24 and {"transition", "fade", "idleBg"} <= {i[0] for i in bs0.ITEMS} and bs0.DEFAULTS["transition"] == "fade")
print("=== 1. Prima pornire fără Biblie")
i = s.get("/api/info"); ok("hasBible=False, app=Scriptora", i["hasBible"] is False and i["app"] == "Scriptora", i)
ok("/api/books gol; căutarea dă mesaj clar", s.get("/api/books") == [] and "Importă" in s.get("/api/lookup?q=ioan 3 16")["msg"])
html = urllib.request.urlopen("http://127.0.0.1:8801/").read().decode()
ok("panoul conține ecranul „Bine ai venit în Scriptora” + logo + butonul", all(x in html for x in ["Bine ai venit în Scriptora", "Pentru a începe, importă Biblia pe care dorești să o folosești.", "Importă Biblia", "/logo.png", "Zefania XML"]))
ok("fără Biblie demo în aplicație", "DEMO" not in open(APP, encoding="utf-8").read().split("def lookup")[0])

print("=== 2. XML invalid / incomplet (nu se activează nimic)")
for f, frag in [("malformed.xml", "invalid sau deteriorat"), ("html.xml", "XML"), ("wrongroot.xml", "XMLBIBLE"), ("entity.xml", "entități"), ("empty.xml", "gol"),
                ("notxml.xml", "Format necunoscut"), ("missing.xml", "Obadia"), ("gap.xml", "capitolul 2"), ("emptyverses.xml", "goale")]:
    r = s.upload(FX + "/" + f); ok("%-16s respins: %s" % (f, (r.get("error") or "")[:70]), (not r.get("ok")) and frag in r.get("error", ""), r)
lib = s.get("/api/bible/library")
ok("după toate respingerile: bibliotecă goală, nimic activ, folder staging curat", lib["bibles"] == [] and not lib["hasBible"] and os.listdir(D + "/bibles/.staging") == [] , os.listdir(D + "/bibles/.staging"))
r = s.post("/api/bible/commit", {"token": "inventat", "activate": True}); ok("commit cu token invalid → eroare clară", not r["ok"] and "expirat" in r["error"])

print("=== 3. Import Zefania valid + foldere persistente")
st, cm = s.imp(FX + "/A.xml")
ok("stage: 66 cărți, 4×3×66 versete, format Zefania XML", st["ok"] and st["info"]["books"] == 66 and st["info"]["verses"] == 66 * 12 and st["info"]["format"] == "Zefania XML", st)
ok("commit+activare: hasBible, nume, căutare funcționează", cm["ok"] and cm["hasBible"] and s.get("/api/info")["name"] == "Biblia Test A" and s.get("/api/lookup?q=ps 2 1")["type"] == "ref")
files = os.listdir(D + "/bibles"); ok("fișier în <date>/bibles/ + library.json", any(f.endswith(".xml") for f in files) and "library.json" in files, files)
print("=== 4. Repornire după import")
s.stop(); s = Srv(D); ok("Biblia rămâne activă după repornire", s.get("/api/info")["hasBible"] and s.get("/api/info")["name"] == "Biblia Test A")
print("=== 5. A doua Biblie + 6. schimbare")
s.post("/api/state", {"visible": True, "label": "Ioan 3:16", "text": "text"})
st, cm = s.imp(FX + "/B.xml", activate=False)
ok("B importată fără activare: 2 în bibliotecă, A rămâne activă", cm["ok"] and len(cm["bibles"]) == 2 and s.get("/api/info")["name"] == "Biblia Test A" and s.get("/api/state")["visible"] is True)
bid = [b for b in cm["bibles"] if b["name"] == "Biblia Test B"][0]["id"]
sA = s.upload(FX + "/A.xml"); cA = s.post("/api/bible/commit", {"token": sA["token"], "activate": False})
ok("același conținut nu se dublează (already=true, tot 2 în bibliotecă)", cA["ok"] and cA["already"] and len(cA["bibles"]) == 2)
sC = s.upload(FX + "/B.xml"); s.post("/api/bible/cancel", {"token": sC["token"]}); ok("import anulat: staging curat", os.listdir(D + "/bibles/.staging") == [])
r = s.post("/api/bible/activate", {"id": bid})
ok("schimbarea activă → B; proiecția e golită (nu rămâne text din Biblia veche)", r["ok"] and s.get("/api/info")["name"] == "Biblia Test B" and s.get("/api/state")["visible"] is False)
ok("activarea unei Biblii inexistente → eroare, B rămâne activă", not s.post("/api/bible/activate", {"id": "nu-exista"})["ok"] and s.get("/api/info")["name"] == "Biblia Test B")
print("=== Siguranță: importul nou NU o strică pe cea veche")
sD = s.upload(FX + "/A.xml".replace("A", "A")); 
shutil.copy(FX + "/missing.xml", FX + "/Z.xml"); sZ = s.upload(FX + "/B.xml")
tok = sZ["token"]; stg = [f for f in os.listdir(D + "/bibles/.staging")]; open(D + "/bibles/.staging/" + stg[-1], "w").write("<XMLBIBLE>deteriorat între validare și confirmare")
r = s.post("/api/bible/commit", {"token": sD["token"], "activate": True}) if False else s.post("/api/bible/commit", {"token": tok, "activate": True})
ok("fișier stricat între pași → commit respins, B rămâne activă, biblioteca neschimbată", not r["ok"] and s.get("/api/info")["name"] == "Biblia Test B" and len(s.get("/api/bible/library")["bibles"]) == 2, r)
s.post("/api/bible/cancel", {"token": sD["token"]})
print("=== 7. Eliminare")
r = s.post("/api/bible/remove", {"id": bid}); ok("eliminat B (activă) → A devine activă", r["ok"] and s.get("/api/info")["name"] == "Biblia Test A" and len(r["bibles"]) == 1)
r = s.post("/api/bible/remove", {"id": r["active"]}); i = s.get("/api/info")
ok("eliminat ultima → hasBible=False (ecran de import imediat), fișiere șterse", r["ok"] and not i["hasBible"] and r["bibles"] == [] and not [f for f in os.listdir(D + "/bibles") if f.endswith(".xml")])
s.stop(); s = Srv(D); ok("după repornire fără Biblie → din nou ecranul de import", not s.get("/api/info")["hasBible"])
print("=== 8. Biblia supraviețuiește actualizării / mutării aplicației")
s.imp(FX + "/A.xml"); s.post("/api/state", {"settings": {"idleBg": True, "ibgType": "solid", "icolor1": "#112233", "nu_exista": 1}}); s.stop()
newdir = tempfile.mkdtemp(prefix="app-nou-"); shutil.copy(APP, newdir + "/bibleshow.py")
s = Srv(D, script=newdir + "/bibleshow.py", port=8802)
ok("versiune nouă / alt folder, aceleași date → Biblia activă", s.get("/api/info")["hasBible"] and s.get("/api/info")["name"] == "Biblia Test A")
st = s.get("/api/state")["settings"]; ok("setările (inclusiv fundalul idle) păstrate; cheie necunoscută respinsă", st["idleBg"] is True and st["ibgType"] == "solid" and st["icolor1"] == "#112233" and "nu_exista" not in st)
ok("settings.json în folderul de date, scris atomic (fără .tmp rămase)", os.path.exists(D + "/settings.json") and not [f for f in os.listdir(D) if f.startswith(".tmp")])
log = open(D + "/logs/scriptora.log", encoding="utf-8").read()
ok("jurnal util: import respins, adăugare, activare", "Import respins" in log and "Biblie adăugată" in log and "Biblie activată" in log)
print("=== 9. Proiecția Live + SSE")
c = http.client.HTTPConnection("127.0.0.1", 8802, timeout=5); c.request("GET", "/api/events"); resp = c.getresponse()
first = resp.readline().decode(); resp.readline()
s.post("/api/state", {"visible": True, "label": "Psalmii 2:1", "text": "verset"}); ev = ""
for _ in range(6):
    ln = resp.readline().decode()
    if ln.startswith("data:") and "Psalmii 2:1" in ln: ev = ln; break
ok("SSE: starea inițială + actualizarea ajung la ecranul de proiecție", first.startswith("data:") and '"visible": true' in ev, ev[:80]); c.close()
live = urllib.request.urlopen("http://127.0.0.1:8802/live").read().decode()
ok("/live: titlu Scriptora, logo idle, fundal pe moduri", "Scriptora – Live" in live and 'id="brand"' in live and "applyBg(s,!!st.visible)" in live and "s['i'+k]" in live)
ok("logo + iconiță servite (PNG)", urllib.request.urlopen("http://127.0.0.1:8802/logo.png").read()[:4] == b"\x89PNG" and urllib.request.urlopen("http://127.0.0.1:8802/favicon.ico").read()[:4] == b"\x89PNG")
s.stop()
print("=== 10. Migrare din BibleShow (folderul vechi) la calea implicită Linux")
H = tempfile.mkdtemp(prefix="home-"); old = H + "/.config/BibleShow/data"; os.makedirs(old + "/media")
shutil.copy(FX + "/A.xml", old + "/RCCV.xml"); json.dump({"idleMode": "black", "fade": 500}, open(old + "/settings.json", "w")); open(old + "/media/fundal.png", "wb").write(b"\x89PNG\r\n")
s = Srv(None, port=8803, home=H); i = s.get("/api/info")
ok("migrat: Biblia, setările, media; folderul nou = ~/.local/share/Scriptora/bibles/", i["hasBible"] and s.get("/api/state")["settings"]["idleMode"] == "black" and "fundal.png" in s.get("/api/media")
   and os.path.isdir(H + "/.local/share/Scriptora/bibles") and i["dataDir"] == H + "/.local/share/Scriptora", i)
s.stop()
H2 = tempfile.mkdtemp(prefix="home2-"); app2 = tempfile.mkdtemp(prefix="appvechi-"); shutil.copy(APP, app2 + "/bibleshow.py"); shutil.copy(FX + "/B.xml", app2 + "/biblie-veche.xml")
s = Srv(None, port=8804, script=app2 + "/bibleshow.py", home=H2); ok("migrat și din structura veche (Biblie lângă script)", s.get("/api/info")["name"] == "Biblia Test B"); s.stop()
print("=== 11. BIBLE_FILE (dezvoltare) și foldere")
s = Srv(tempfile.mkdtemp(), port=8805, env={"BIBLE_FILE": FX + "/A.xml"}); lib = s.get("/api/bible/library")
ok("BIBLE_FILE: încărcată, gestionarea din aplicație blocată cu mesaj clar", lib["hasBible"] and lib["locked"] and not s.post("/api/bible/remove", {"id": "x"})["ok"]); s.stop()
print("\nREZULTAT: %d/%d teste trecute" % (sum(RES), len(RES)))
sys.exit(0 if all(RES) else 1)
