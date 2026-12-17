#!/usr/bin/env python3
"""Scriptora (Linux, macOS, Windows): panou de control (/) + ecran de proiecție (/live).
Rulare: python3 bibleshow.py   ->  http://127.0.0.1:8000
Biblia se importă din aplicație (Zefania XML) și se păstrează în folderul de date al utilizatorului:
  Linux ~/.local/share/Scriptora/bibles/ · Windows %APPDATA%/Scriptora/bibles/ · macOS ~/Library/Application Support/Scriptora/bibles/
Variabile: PORT (implicit 8000), SCRIPTORA_DATA (alt folder de date), BIBLE_FILE (doar dezvoltare: forțează o Biblie)
Necesită doar: pip install flask
"""
import base64, hashlib, json, logging, os, queue, re, secrets, shutil, sys, tempfile, threading, unicodedata, urllib.request
from datetime import datetime
from pathlib import Path
from flask import Flask, Response, jsonify, request, send_from_directory
from werkzeug.serving import make_server
from werkzeug.utils import secure_filename

APP_NAME = "Scriptora"
APP_VERSION = "1.1.0"


class BibleError(Exception):
    """Eroare de import/validare a unei Biblii, cu mesaj afișabil utilizatorului."""


def user_data_root():
    env = os.environ.get("SCRIPTORA_DATA") or os.environ.get("BIBLESHOW_DATA")  # BIBLESHOW_DATA: compatibilitate cu versiunile vechi
    if env:
        return Path(env)
    home = Path.home()
    if sys.platform.startswith("win"):
        return Path(os.environ.get("APPDATA") or str(home / "AppData" / "Roaming")) / APP_NAME
    if sys.platform == "darwin":
        return home / "Library" / "Application Support" / APP_NAME
    return Path(os.environ.get("XDG_DATA_HOME") or str(home / ".local" / "share")) / APP_NAME


DATA = user_data_root()
try:
    (DATA / "bibles").mkdir(parents=True, exist_ok=True)
except OSError:  # folder de date imposibil de scris: folosim unul temporar, ca aplicația să pornească totuși
    DATA = Path(tempfile.gettempdir()) / APP_NAME
    (DATA / "bibles").mkdir(parents=True, exist_ok=True)
BASE = DATA  # nume păstrat pentru compatibilitate
BIBLES_DIR, STAGING, LOG_DIR = DATA / "bibles", DATA / "bibles" / ".staging", DATA / "logs"
MEDIA = DATA / "media"
SETTINGS_FILE = DATA / "settings.json"
for _d in (STAGING, MEDIA, LOG_DIR):
    _d.mkdir(parents=True, exist_ok=True)

log = logging.getLogger("scriptora")
log.setLevel(logging.INFO)
try:
    from logging.handlers import RotatingFileHandler
    _fh = RotatingFileHandler(str(LOG_DIR / "scriptora.log"), maxBytes=512 * 1024, backupCount=3, encoding="utf-8")
    _fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    log.addHandler(_fh)
except OSError:
    pass


def add_console_log():
    h = logging.StreamHandler()
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    log.addHandler(h)


PORT = int(os.environ.get("PORT", 8000))


def norm(s):
    s = unicodedata.normalize("NFD", s.lower())
    return "".join(c for c in s if unicodedata.category(c) != "Mn")


def compress(s):
    return re.sub(r"[^a-z0-9]", "", norm(s))


# ---------------------------------------------------------------- cărți
BOOKS_RAW = """gen|Geneza|gen,ge,gn,geneza
exo|Exodul|ex,exo,exod,exodul
lev|Leviticul|lev,le,leviticul
num|Numeri|num,nu,numeri
deu|Deuteronomul|deut,deu,dt,deuteronom,deuteronomul
ios|Iosua|ios,iosua,josua
jud|Judecătorii|jud,judec,jdc,judecatori,judecatorii
rut|Rut|rut,ru
1sa|1 Samuel|1sam,1sa,1sm,1samuel
2sa|2 Samuel|2sam,2sa,2sm,2samuel
1re|1 Regi|1reg,1re,1regi
2re|2 Regi|2reg,2re,2regi
1cr|1 Cronici|1cron,1cr,1cronici
2cr|2 Cronici|2cron,2cr,2cronici
ezr|Ezra|ezra,ezr
nee|Neemia|neem,nee,ne,neemia
est|Estera|est,es,estera
iov|Iov|iov
psa|Psalmii|ps,psa,psalm,psalmi,psalmii,pslm
pro|Proverbele|prov,pro,pr,proverbe,proverbele
ecl|Eclesiastul|ecl,ecle,eclesiast,eclesiastul
can|Cântarea Cântărilor|cant,can,cc,cantarea,cantareacantarilor
isa|Isaia|is,isa,isaia
ier|Ieremia|ier,ieremia
pla|Plângerile lui Ieremia|plang,pla,plangeri,plangerile,plangerileluiieremia
eze|Ezechiel|ez,eze,ezec,ezechiel
dan|Daniel|dan,dn,daniel
ose|Osea|os,ose,osea
ioe|Ioel|ioel,ioe
amo|Amos|am,amo,amos
oba|Obadia|ob,oba,obad,obadia
ion|Iona|iona,ion
mic|Mica|mi,mic,mica
nah|Naum|na,nah,naum
hab|Habacuc|hab,habacuc
tef|Țefania|tef,tefania,sof,sofonia
hag|Hagai|hag,hagai
zah|Zaharia|zah,zaha,zaharia
mal|Maleahi|mal,maleahi
mat|Matei|mat,mt,matei
mar|Marcu|mar,mc,marc,marcu
luc|Luca|luc,lc,luca
ioa|Ioan|ioan,in,ioa
fap|Faptele Apostolilor|fap,fapte,faptele,fa,fapteleapostolilor
rom|Romani|rom,ro,romani
1co|1 Corinteni|1cor,1co,1corinteni
2co|2 Corinteni|2cor,2co,2corinteni
gal|Galateni|gal,galateni
efe|Efeseni|ef,efe,efes,efeseni
fil|Filipeni|fil,filip,flp,filipeni
col|Coloseni|col,colos,coloseni
1te|1 Tesaloniceni|1tes,1te,1tesal,1tesaloniceni
2te|2 Tesaloniceni|2tes,2te,2tesal,2tesaloniceni
1ti|1 Timotei|1tim,1ti,1timotei
2ti|2 Timotei|2tim,2ti,2timotei
tit|Tit|tit
flm|Filimon|filim,flm,filimon
evr|Evrei|evr,ev,evrei
iac|Iacov|iac,ia,iacov
1pe|1 Petru|1pet,1pe,1petru
2pe|2 Petru|2pet,2pe,2petru
1io|1 Ioan|1ioan,1io,1in
2io|2 Ioan|2ioan,2io,2in
3io|3 Ioan|3ioan,3io,3in
iud|Iuda|iuda,iud,iu
apo|Apocalipsa|apoc,apo,ap,apocalipsa"""

CODES, NAMES, ALIAS = [], {}, {}
_rows = [r.split("|") for r in BOOKS_RAW.splitlines()]
for code, name, _ in _rows:
    CODES.append(code)
    NAMES[code] = name
for code, name, al in _rows:
    for a in al.split(","):
        ALIAS.setdefault(compress(a), code)
for code, name, _ in _rows:
    ALIAS.setdefault(compress(name), code)
ORDER = {c: i for i, c in enumerate(CODES)}


def resolve_book(key):
    if key in ALIAS:
        return ALIAS[key]
    if len(key) < 2:
        return None
    c = {code for a, code in ALIAS.items() if a.startswith(key)}
    return min(c, key=ORDER.get) if c else None


def parse_ref(q):
    s = re.sub(r"[^a-z0-9]+", " ", norm(q))
    s = re.sub(r"(?<=\d)(?=[a-z])|(?<=[a-z])(?=\d)", " ", s).strip()
    t = s.split()
    if not t:
        return None
    if t[0] in ("1", "2", "3") and len(t) > 1 and t[1].isalpha():
        parts, i = [t[0], t[1]], 2
    elif t[0].isalpha():
        parts, i = [t[0]], 1
    else:
        return None
    while i < len(t) and t[i].isalpha():
        parts.append(t[i])
        i += 1
    rest = t[i:]
    if not rest or not all(x.isdigit() for x in rest):
        return None
    code = resolve_book("".join(parts))
    if not code:
        return None
    nums = [int(x) for x in rest]
    return code, nums[0], (nums[1] if len(nums) > 1 else None)


# ---------------------------------------------------------------- Biblia


def _xtext(e):
    out = [e.text or ""]
    for c in e:
        if c.tag.split("}")[-1].upper() not in ("NOTE", "XREF"):
            out.append(_xtext(c))
        out.append(c.tail or "")
    return "".join(out)


def parse_xml(path):
    import xml.etree.ElementTree as ET
    root = ET.parse(str(path)).getroot()
    if root.tag.split("}")[-1].lower() != "xmlbible":
        raise BibleError("Nu este un fișier Zefania XML (lipsește elementul rădăcină XMLBIBLE).")
    tag = lambda e: e.tag.split("}")[-1].lower()
    attr = lambda e, *ns: next((e.get(n) for n in ns if e.get(n) is not None), None)
    title = next((e.text.strip() for e in root.iter() if tag(e) == "title" and e.text and e.text.strip()), None)
    name = attr(root, "biblename", "name") or title or Path(path).stem
    books = {}
    for i, b in enumerate([e for e in root.iter() if tag(e) in ("biblebook", "book")]):
        n = attr(b, "bnumber", "number", "id")
        code = CODES[int(n) - 1] if n and n.isdigit() and 1 <= int(n) <= 66 else None
        code = code or resolve_book(compress(attr(b, "bname", "name", "bsname") or "")) or (CODES[i] if i < 66 else None)
        if not code:
            continue
        chs = {}
        for c in b:
            if tag(c) != "chapter":
                continue
            cn, vs = attr(c, "cnumber", "number"), {}
            for v in c:
                vn = attr(v, "vnumber", "number")
                if tag(v) in ("vers", "verse") and vn and vn.isdigit():
                    vs[int(vn)] = " ".join(_xtext(v).split())
            if cn and cn.isdigit() and vs:
                chs[int(cn)] = vs
        if chs:
            books[code] = chs
    return name, books


def _verses(v):
    if isinstance(v, list):
        out = {}
        for i, x in enumerate(v):
            if isinstance(x, dict):
                out[int(x.get("number", x.get("verse", i + 1)))] = str(x.get("text", x.get("value", "")))
            else:
                out[i + 1] = str(x)
        return out
    return {int(k): str(x) for k, x in v.items()}


def _chapters(c):
    if isinstance(c, list):
        out = {}
        for i, x in enumerate(c):
            if isinstance(x, dict) and "verses" in x:
                out[int(x.get("number", x.get("chapter", i + 1)))] = _verses(x["verses"])
            else:
                out[i + 1] = _verses(x)
        return out
    return {int(k): _verses(x) for k, x in c.items()}


# ---------------------------------------------------------------- biblioteca de Biblii (folder persistent al utilizatorului)
MAX_BIBLE_BYTES = 80 * 1024 * 1024
BIBLE_LOCK = threading.RLock()
STAGED = {}
ENV_BIBLE = Path(os.environ["BIBLE_FILE"]) if os.environ.get("BIBLE_FILE") else None


def atomic_write(path, data):
    """Scriere sigură: fișier temporar în același folder, apoi înlocuire atomică."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".tmp-", suffix=path.suffix)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data if isinstance(data, bytes) else data.encode("utf-8"))
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, str(path))
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _sha1(path):
    h = hashlib.sha1()
    with open(str(path), "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def parse_json(path):
    try:
        data = json.loads(Path(path).read_text("utf-8-sig"))
    except (OSError, ValueError) as e:
        raise BibleError("Fișierul JSON este invalid: %s" % e)
    try:
        name = str(data.get("name") or Path(path).stem)
        raw, books = data["books"], {}
        if isinstance(raw, list):
            for i, b in enumerate(raw):
                code = b.get("id") if b.get("id") in ORDER else None
                code = code or (resolve_book(compress(b["name"])) if b.get("name") else None)
                if not code and isinstance(b.get("number"), int) and 1 <= b["number"] <= 66:
                    code = CODES[b["number"] - 1]
                code = code or (CODES[i] if i < 66 else None)
                if code:
                    books[code] = _chapters(b["chapters"])
        else:
            for k, v in raw.items():
                code = k if k in ORDER else resolve_book(compress(k))
                if code:
                    books[code] = _chapters(v)
    except (KeyError, TypeError, ValueError, AttributeError) as e:
        raise BibleError("Structura fișierului JSON nu este cea așteptată (%s)." % e)
    return name, books


def read_bible_file(path):
    """Citește un fișier Biblie → (nume, {cod: {capitol: {verset: text}}}, format). Ridică BibleError cu mesaj clar."""
    path = Path(path)
    try:
        size = path.stat().st_size
    except OSError as e:
        raise BibleError("Nu pot citi fișierul: %s" % e)
    if size == 0:
        raise BibleError("Fișierul este gol.")
    if size > MAX_BIBLE_BYTES:
        raise BibleError("Fișierul este prea mare (peste %d MB)." % (MAX_BIBLE_BYTES // 1048576))
    with open(str(path), "rb") as f:
        head = f.read(65536)
    first = head.lstrip(b"\xef\xbb\xbf \t\r\n")[:1]
    if first == b"<":
        if b"<!ENTITY" in head.upper():
            raise BibleError("Fișierul XML conține declarații de entități (<!ENTITY) și nu este acceptat din motive de securitate.")
        try:
            name, books = parse_xml(path)
        except BibleError:
            raise
        except Exception as e:  # ET.ParseError și altele
            raise BibleError("Fișierul XML este invalid sau deteriorat: %s" % e)
        return name, books, "Zefania XML"
    if first in (b"{", b"["):
        name, books = parse_json(path)
        return name, books, "JSON"
    raise BibleError("Format necunoscut. Se acceptă Zefania XML (.xml).")


def summarize_bible(name, books, strict=True):
    """Validează structura și întoarce un rezumat. Cu strict=True refuză Bibliile incomplete."""
    if not books:
        raise BibleError("Fișierul nu conține nicio carte biblică recunoscută. Nu pare un fișier Zefania XML valid.")
    verses = sum(len(vs) for chs in books.values() for vs in chs.values())
    filled = sum(1 for chs in books.values() for vs in chs.values() for t in vs.values() if t.strip())
    if strict:
        missing = [NAMES[c] for c in CODES if c not in books]
        if missing:
            raise BibleError("Biblia este incompletă: lipsesc %d din cele 66 de cărți (%s%s)."
                             % (len(missing), ", ".join(missing[:6]), "…" if len(missing) > 6 else ""))
        for c in CODES:
            gaps = [n for n in range(1, max(books[c]) + 1) if n not in books[c]]
            if gaps:
                raise BibleError("Cartea «%s» este incompletă: lipsește capitolul %d." % (NAMES[c], gaps[0]))
        if filled < 0.9 * verses:
            raise BibleError("Prea multe versete sunt goale (%d din %d)." % (verses - filled, verses))
    return dict(name=(name or "").strip()[:120] or "Biblie", books=len(books), verses=verses,
                chapters=sum(len(chs) for chs in books.values()))


def _build_search(books):
    return [(c, ch, v, t, norm(t)) for c in CODES if c in books for ch, vs in sorted(books[c].items()) for v, t in sorted(vs.items())]


def _slug(s):
    return re.sub(r"[^a-z0-9]+", "-", norm(s)).strip("-")[:40] or "biblie"


# ---- manifestul bibliotecii: bibles/library.json
def read_library():
    try:
        d = json.loads((BIBLES_DIR / "library.json").read_text("utf-8"))
    except (OSError, ValueError):
        d = {}
    d = d if isinstance(d, dict) else {}
    bibles = [b for b in d.get("bibles", []) if isinstance(b, dict) and b.get("id") and b.get("file") and (BIBLES_DIR / b["file"]).is_file()]
    active = d.get("active") if any(b["id"] == d.get("active") for b in bibles) else None
    return {"version": 1, "active": active, "bibles": bibles}


def write_library(lib):
    atomic_write(BIBLES_DIR / "library.json", json.dumps(lib, ensure_ascii=False, indent=1))


def add_to_library(path, info, original, copy=False):
    """Adaugă fișierul în bibliotecă. Conținut identic = aceeași Biblie (nu se dublează)."""
    path = Path(path)
    with BIBLE_LOCK:
        bid = _sha1(path)[:10]
        lib = read_library()
        existing = next((b for b in lib["bibles"] if b["id"] == bid), None)
        if existing:
            if not copy:
                path.unlink()
            return existing, True
        target = BIBLES_DIR / ("%s-%s%s" % (_slug(info["name"]), bid, ".json" if info["format"] == "JSON" else ".xml"))
        if copy:
            fd, tmp = tempfile.mkstemp(dir=str(BIBLES_DIR), prefix=".tmp-")
            os.close(fd)
            shutil.copyfile(str(path), tmp)
            os.replace(tmp, str(target))
        else:
            os.replace(str(path), str(target))
        entry = dict(id=bid, name=info["name"], file=target.name, original=str(original)[:200], format=info["format"],
                     books=info["books"], chapters=info["chapters"], verses=info["verses"], size=target.stat().st_size,
                     imported=datetime.now().isoformat(timespec="seconds"))
        lib["bibles"].append(entry)
        write_library(lib)
        log.info("Biblie adăugată în bibliotecă: %s (%s, %d cărți, %d versete) → %s", entry["name"], entry["format"], entry["books"], entry["verses"], target)
        return entry, False


def clear_projection():
    STATE["visible"], STATE["label"], STATE["text"] = False, "", ""
    broadcast()


def activate_bible(bid, hide=True):
    """Activează o Biblie din bibliotecă. Citește și validează ÎNAINTE de a schimba ceva; la eșec rămâne cea veche."""
    global BIBLE, SEARCH, BIBLE_NAME, BIBLE_FILE
    with BIBLE_LOCK:
        if ENV_BIBLE:
            raise BibleError("Biblia este fixată prin variabila BIBLE_FILE; schimbarea nu este posibilă.")
        lib = read_library()
        entry = next((b for b in lib["bibles"] if b["id"] == bid), None)
        if not entry:
            raise BibleError("Biblia selectată nu mai este instalată.")
        path = BIBLES_DIR / entry["file"]
        name, books, _ = read_bible_file(path)
        if not books:
            raise BibleError("Fișierul Bibliei nu conține cărți.")
        search = _build_search(books)
        lib["active"] = bid
        write_library(lib)
        BIBLE, SEARCH, BIBLE_NAME, BIBLE_FILE = books, search, entry.get("name") or name, path
        log.info("Biblie activată: %s (%s)", BIBLE_NAME, path.name)
    if hide:
        clear_projection()


def unload_bible():
    global BIBLE, SEARCH, BIBLE_NAME, BIBLE_FILE
    BIBLE, SEARCH, BIBLE_NAME, BIBLE_FILE = {}, [], "", None


def remove_bible(bid):
    """Elimină o Biblie. Dacă era cea activă, se activează următoarea instalată; dacă nu mai există niciuna → ecranul de import."""
    with BIBLE_LOCK:
        if ENV_BIBLE:
            raise BibleError("Biblia este fixată prin variabila BIBLE_FILE; nu poate fi eliminată din aplicație.")
        lib = read_library()
        entry = next((b for b in lib["bibles"] if b["id"] == bid), None)
        if not entry:
            raise BibleError("Biblia nu mai este instalată.")
        was_active = lib["active"] == bid
        lib["bibles"] = [b for b in lib["bibles"] if b["id"] != bid]
        if was_active:
            lib["active"] = lib["bibles"][0]["id"] if lib["bibles"] else None
        write_library(lib)  # întâi manifestul, apoi fișierul
        try:
            (BIBLES_DIR / entry["file"]).unlink()
        except OSError as e:
            log.warning("Nu am putut șterge %s: %s", entry["file"], e)
        log.info("Biblie eliminată: %s", entry["name"])
        if was_active:
            if lib["active"]:
                try:
                    activate_bible(lib["active"])
                except BibleError as e:
                    log.error("Nu pot activa următoarea Biblie: %s", e)
                    unload_bible()
            else:
                unload_bible()
                clear_projection()


def stage_upload(storage, original):
    """Pasul 1 al importului: salvează fișierul trimis într-un folder temporar și îl validează. Nu modifică nimic din bibliotecă."""
    STAGING.mkdir(parents=True, exist_ok=True)
    now = datetime.now().timestamp()
    for old in STAGING.glob("*"):  # curățăm importurile abandonate
        try:
            if now - old.stat().st_mtime > 3600:
                old.unlink()
        except OSError:
            pass
    token = secrets.token_hex(8)
    path = STAGING / (token + ".upload")
    storage.save(str(path))
    try:
        name, books, fmt = read_bible_file(path)
        info = summarize_bible(name, books)
    except BibleError:
        path.unlink()
        raise
    except Exception as e:
        path.unlink()
        log.exception("Eroare neașteptată la validarea Bibliei")
        raise BibleError("Eroare neașteptată la validare: %s" % e)
    info.update(format=fmt, original=os.path.basename(original)[:200], size=path.stat().st_size)
    STAGED[token] = dict(path=str(path), info=info)
    log.info("Import validat (în așteptare): %s – %s, %d cărți, %d versete", info["original"], info["name"], info["books"], info["verses"])
    return token, info


def commit_staged(token, activate):
    """Pasul 2: mută fișierul validat în bibliotecă (re-validat) și, la cerere, îl activează. Biblia veche nu este atinsă."""
    with BIBLE_LOCK:
        st = STAGED.get(token)
        if not st or not Path(st["path"]).is_file():
            STAGED.pop(token, None)
            raise BibleError("Importul a expirat. Alege din nou fișierul.")
        if activate and ENV_BIBLE:
            raise BibleError("Biblia este fixată prin variabila BIBLE_FILE; schimbarea nu este posibilă.")
        path = Path(st["path"])
        try:
            name, books, fmt = read_bible_file(path)
            info = summarize_bible(name, books)
            info["format"] = fmt
        except BibleError:
            STAGED.pop(token, None)
            path.unlink()
            raise
        entry, already = add_to_library(path, info, st["info"]["original"])
        STAGED.pop(token, None)
        if activate:
            activate_bible(entry["id"])
        return entry, already


def cancel_staged(token):
    st = STAGED.pop(token, None)
    if st:
        try:
            Path(st["path"]).unlink()
        except OSError:
            pass
        log.info("Import anulat de utilizator.")


def lib_payload():
    lib = read_library()
    return dict(ok=True, hasBible=bool(BIBLE), active=lib["active"], dir=str(BIBLES_DIR), locked=bool(ENV_BIBLE),
                bibles=[dict(b, active=(b["id"] == lib["active"])) for b in lib["bibles"]],
                loaded=dict(name=BIBLE_NAME, books=len(BIBLE), verses=len(SEARCH), file=BIBLE_FILE.name if BIBLE_FILE else None))


# ---- migrare din structura veche (BibleShow): setări, media și Biblia se mută o singură dată în folderul nou
def legacy_roots():
    home = Path.home()
    if sys.platform.startswith("win"):
        old = Path(os.environ.get("APPDATA") or str(home / "AppData" / "Roaming")) / "BibleShow" / "data"
    elif sys.platform == "darwin":
        old = home / "Library" / "Application Support" / "BibleShow" / "data"
    else:
        old = Path(os.environ.get("XDG_CONFIG_HOME") or str(home / ".config")) / "BibleShow" / "data"
    out = []
    for r in (old, DATA, Path(__file__).resolve().parent):
        if r.is_dir() and r not in out:
            out.append(r)
    return out


def migrate_legacy():
    if (BIBLES_DIR / "library.json").exists():
        return
    for root in legacy_roots():
        try:
            if root != DATA:
                if not SETTINGS_FILE.exists() and (root / "settings.json").is_file():
                    shutil.copy2(str(root / "settings.json"), str(SETTINGS_FILE))
                    log.info("Migrare: setări copiate din %s", root)
                if (root / "media").is_dir():
                    for f in (root / "media").iterdir():
                        if f.is_file() and not (MEDIA / f.name).exists():
                            shutil.copy2(str(f), str(MEDIA / f.name))
            cands = sorted(root.glob("*.xml")) + ([root / "cornilescu.json"] if (root / "cornilescu.json").is_file() else [])
            for cand in cands:
                try:
                    name, books, fmt = read_bible_file(cand)
                    info = summarize_bible(name, books, strict=False)  # Biblia veche funcționa deja: nu o blocăm
                    info["format"] = fmt
                    add_to_library(cand, info, cand.name, copy=True)
                    log.info("Migrare: Biblie preluată din %s", cand)
                    return
                except BibleError as e:
                    log.warning("Migrare: %s ignorat (%s)", cand.name, e)
        except OSError as e:
            log.warning("Migrare din %s eșuată: %s", root, e)


BIBLE, SEARCH, BIBLE_NAME, BIBLE_FILE = {}, [], "", None


def init_library():
    global BIBLE, SEARCH, BIBLE_NAME, BIBLE_FILE, ENV_BIBLE
    for junk in list(STAGING.glob("*")) + list(BIBLES_DIR.glob(".tmp-*")):
        try:
            junk.unlink()
        except OSError:
            pass
    if ENV_BIBLE:
        try:
            name, books, _ = read_bible_file(ENV_BIBLE)
            BIBLE, SEARCH, BIBLE_NAME, BIBLE_FILE = books, _build_search(books), name, ENV_BIBLE
            log.info("Biblie încărcată din BIBLE_FILE: %s", ENV_BIBLE)
            return
        except BibleError as e:
            log.error("BIBLE_FILE (%s) este invalid: %s – îl ignor.", ENV_BIBLE, e)
            ENV_BIBLE = None
    migrate_legacy()
    lib = read_library()
    bid = lib["active"] or (lib["bibles"][0]["id"] if lib["bibles"] else None)
    if bid:
        try:
            activate_bible(bid, hide=False)
        except BibleError as e:
            log.error("Nu pot încărca Biblia activă: %s", e)
    else:
        log.info("Nicio Biblie instalată – se afișează ecranul de import.")


init_library()


# ---------------------------------------------------------------- stare
TRANSITIONS = [
    ("fade", "Fade"),
    ("slide-up", "Slide sus"),
    ("slide-down", "Slide jos"),
    ("slide-left", "Slide stânga"),
    ("slide-right", "Slide dreapta"),
    ("push-up", "Push sus"),
    ("push-left", "Push stânga"),
    ("push-right", "Push dreapta"),
    ("zoom-in", "Zoom in"),
    ("zoom-out", "Zoom out"),
    ("pop", "Pop elastic"),
    ("shrink", "Shrink"),
    ("blur", "Blur"),
    ("blur-zoom", "Blur + Zoom"),
    ("reveal-h", "Reveal oriz."),
    ("reveal-v", "Reveal vert."),
    ("cinema", "Cinema"),
    ("flip-x", "Flip 3D X"),
    ("flip-y", "Flip 3D Y"),
    ("tilt", "Tilt 3D"),
    ("rotate", "Rotate"),
    ("swing", "Swing"),
    ("drop", "Drop"),
    ("none", "Fără"),
]

DEFAULTS = dict(bgType="gradient", anim="aurora", animSpeed=1.0, color1="#0b1d3a", color2="#000000", color3="#3d8bff",
                angle=160, media="", overlay=0.35, idleMode="clock", textColor="#ffffff", labelColor="#f5c542",
                fontFamily="Georgia, serif", maxFont=9, showLabel=True, aspect="16/9", margin=7, align="center",
                clockStyle="digital", format24=True, showSeconds=False, blinkColon=False, clockSize=24,
                clockColor="#ffffff", clockFont="", clockPos="c", showDate=True, dateStyle="long",
                title="", titleSize=6, cdOn=False, cdTime="10:00", cdLabel="Începem în",
                tickOn=False, tickText="", tickSpeed=4, logoOn=False, logoFile="", logoPos="tr", logoSize=12, transition="fade", fade=500, idleLogo=True, idleBg=False, ibgType="animated", ianim="aurora", ianimSpeed=1.0,
                icolor1="#050b1a", icolor2="#2a6cff", icolor3="#19c9a5", iangle=160, imedia="", ioverlay=0.2, ui={})
STATE = {"visible": False, "label": "", "text": "", "settings": dict(DEFAULTS)}
try:
    STATE["settings"].update({k: v for k, v in json.loads(SETTINGS_FILE.read_text()).items() if k in DEFAULTS})
except Exception:
    pass
CLIENTS, LOCK = [], threading.Lock()


def broadcast():
    msg = json.dumps(STATE)
    with LOCK:
        for c in CLIENTS:
            c.put(msg)


app = Flask(__name__)


@app.get("/")
def panel():
    return Response(PANEL_HTML, mimetype="text/html")


@app.get("/live")
def live():
    return Response(LIVE_HTML, mimetype="text/html")


@app.get("/api/state")
def get_state():
    return jsonify(STATE)


@app.post("/api/state")
def set_state():
    b = request.get_json(force=True, silent=True) or {}
    for k in ("visible", "label", "text"):
        if k in b:
            STATE[k] = b[k]
    if isinstance(b.get("settings"), dict):
        STATE["settings"].update({k: v for k, v in b["settings"].items() if k in DEFAULTS})
        atomic_write(SETTINGS_FILE, json.dumps(STATE["settings"], indent=1))
    broadcast()
    return jsonify(STATE)


@app.get("/api/events")
def events():
    q = queue.Queue()
    with LOCK:
        CLIENTS.append(q)

    def gen():
        try:
            yield "data: %s\n\n" % json.dumps(STATE)
            while True:
                try:
                    yield "data: %s\n\n" % q.get(timeout=15)
                except queue.Empty:
                    yield ": ping\n\n"
        finally:
            with LOCK:
                CLIENTS.remove(q)
    return Response(gen(), mimetype="text/event-stream",
                    headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


def chapter_payload(code, ch, v):
    if not BIBLE:
        return jsonify(type="error", msg="Nu este instalată nicio Biblie.")
    if code not in BIBLE:
        return jsonify(type="error", msg="Cartea %s nu există în fișierul încărcat." % NAMES[code])
    if ch not in BIBLE[code]:
        return jsonify(type="error", msg="%s nu are capitolul %d." % (NAMES[code], ch))
    vs = sorted(BIBLE[code][ch].items())
    if v == -1:
        v = vs[-1][0]
    elif v is None:
        v = vs[0][0]
    elif v not in BIBLE[code][ch]:
        return jsonify(type="error", msg="%s %d:%d nu există." % (NAMES[code], ch, v))
    return jsonify(type="ref", book=code, bookName=NAMES[code], chapter=ch,
                   nch=max(BIBLE[code]), verse=v, verses=[[a, b] for a, b in vs])


def search_verses(q, rng="bible", accent=False, whole=False, wild=False, limit=200):
    pats = []
    for w in q.split():
        w = w if accent else norm(w)
        body = "".join(r"\w*" if c == "*" else r"\w" if c == "?" else re.escape(c) for c in w) if wild else re.escape(w)
        pats.append(re.compile((r"(?<!\w)" + body + r"(?!\w)") if whole else body, re.I))
    out = []
    for code, ch, v, t, n in (SEARCH if pats else []):
        o = ORDER[code]
        if (rng == "ot" and o >= 39) or (rng == "nt" and o < 39) or (rng in ORDER and code != rng):
            continue
        hay, spans = (t if accent else n), []
        for pt in pats:
            ms = [m.span() for m in pt.finditer(hay)]
            if not ms:
                break
            spans += ms
        else:
            merged = []
            for a, b in sorted(spans):
                if merged and a <= merged[-1][1]:
                    merged[-1][1] = max(merged[-1][1], b)
                else:
                    merged.append([a, b])
            if len(hay) != len(t):
                merged = []
            out.append(dict(book=code, bookName=NAMES[code], chapter=ch, verse=v, text=t, spans=merged))
            if len(out) >= limit:
                break
    return out


@app.get("/api/search")
def search_api():
    a = request.args
    return jsonify(search_verses(a.get("q", "").strip(), a.get("range", "bible"),
                                 a.get("accent") == "1", a.get("whole") == "1", a.get("wild") == "1"))


@app.get("/api/lookup")
def lookup():
    q = request.args.get("q", "").strip()
    if not q:
        return jsonify(type="error", msg="Introdu o referință sau cuvinte cheie.")
    if not BIBLE:
        return jsonify(type="error", msg="Nu este instalată nicio Biblie. Importă una din Setări → Biblie.")
    r = parse_ref(q)
    if r:
        return chapter_payload(*r)
    res = search_verses(q, limit=60)
    if not res:
        return jsonify(type="error", msg="Nicio potrivire pentru „%s”." % q)
    return jsonify(type="search", results=res)


@app.get("/api/chapter")
def chapter():
    try:
        return chapter_payload(request.args["book"], int(request.args["chapter"]), int(request.args.get("verse", 1)))
    except (KeyError, ValueError):
        return jsonify(type="error", msg="Cerere invalidă.")


@app.get("/api/books")
def books_list():
    return jsonify([dict(code=c, name=NAMES[c], i=ORDER[c], chs=sorted(BIBLE[c])) for c in CODES if c in BIBLE])


def _err(msg, code=400):
    return jsonify(ok=False, error=msg), code


def _body():
    return request.get_json(force=True, silent=True) or {}


@app.get("/api/info")
def info():
    return jsonify(app=APP_NAME, version=APP_VERSION, name=BIBLE_NAME, books=len(BIBLE), verses=len(SEARCH),
                   hasBible=bool(BIBLE), clients=len(CLIENTS), dataDir=str(DATA))


@app.get("/api/bible/library")
def api_bible_library():
    return jsonify(lib_payload())


@app.post("/api/bible/stage")
def api_bible_stage():
    f = request.files.get("file")
    if not f or not f.filename:
        return _err("Nu a fost trimis niciun fișier.")
    try:
        token, info_ = stage_upload(f, f.filename)
    except BibleError as e:
        log.warning("Import respins (%s): %s", f.filename, e)
        return _err(str(e))
    except Exception:
        log.exception("Eroare neașteptată la import")
        return _err("Eroare neașteptată la citirea fișierului. Detalii în jurnal (folderul logs).", 500)
    return jsonify(ok=True, token=token, info=info_, hasBible=bool(BIBLE))


def _lib_action(fn, **extra):
    try:
        res = fn()
    except BibleError as e:
        log.warning("Acțiune respinsă: %s", e)
        return _err(str(e))
    except Exception:
        log.exception("Eroare neașteptată în biblioteca de Biblii")
        return _err("Eroare neașteptată. Detalii în jurnal (folderul logs).", 500)
    payload = lib_payload()
    payload.update(extra)
    if isinstance(res, tuple):
        payload.update(entry=res[0], already=res[1])
    return jsonify(payload)


@app.post("/api/bible/commit")
def api_bible_commit():
    b = _body()
    return _lib_action(lambda: commit_staged(str(b.get("token", "")), bool(b.get("activate"))))


@app.post("/api/bible/cancel")
def api_bible_cancel():
    cancel_staged(str(_body().get("token", "")))
    return jsonify(ok=True)


@app.post("/api/bible/activate")
def api_bible_activate():
    b = _body()
    return _lib_action(lambda: activate_bible(str(b.get("id", ""))))


@app.post("/api/bible/remove")
def api_bible_remove():
    b = _body()
    return _lib_action(lambda: remove_bible(str(b.get("id", ""))))


@app.get("/logo.png")
def logo_png():
    return Response(LOGO_PNG, mimetype="image/png", headers={"Cache-Control": "public, max-age=86400"})


@app.get("/icon.png")
@app.get("/favicon.ico")
def icon_png():
    return Response(ICON_PNG, mimetype="image/png", headers={"Cache-Control": "public, max-age=86400"})


@app.get("/api/media")
def media_list():
    return jsonify(sorted(p.name for p in MEDIA.iterdir() if p.is_file()))


@app.post("/api/upload")
def upload():
    f = request.files.get("file")
    if not f or not secure_filename(f.filename):
        return jsonify(ok=False), 400
    f.save(MEDIA / secure_filename(f.filename))
    return jsonify(ok=True, name=secure_filename(f.filename))


@app.get("/media/<path:name>")
def media(name):
    return send_from_directory(MEDIA, name)


# ---------------------------------------------------------------- UI panou
PANEL_HTML = r"""<!doctype html><html lang="ro"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Scriptora – Control</title><link rel="icon" href="/icon.png">
<style>
:root{--bg:#0a1120;--pn:#101a2f;--ln:#22314f;--ac:#3d8bff;--gd:#f5c542;--tx:#e6ebf5;--mu:#8190ae;--in:#0a1120;--el:#1b2b4b;--elh:#25396a;--elb:#2c4170;--h1:#1b3a76;--h2:#14264a;--h3t:#cfe0ff;--card:#14213b;--cardb:#1d2d4d;--cardh:#192b4d;--verbg:#0d2a52;--vert:#bcd7ff;--glow:#14254a;--mu2:#b9c3d9;--r:14px;--gap:10px}
*{box-sizing:border-box}
body{margin:0;background:radial-gradient(1200px 600px at 20% -10%,var(--glow),transparent),var(--bg);color:var(--tx);font:var(--fs,14px)/1.35 var(--ff,"Segoe UI",system-ui,-apple-system,sans-serif);height:100vh;height:100dvh;display:grid;grid-template-rows:54px 1fr 26px;overflow:hidden}
header{display:flex;gap:12px;align-items:center;padding:0 16px}
.logo{font-weight:800;font-size:18px;color:var(--gd);white-space:nowrap}
#q{flex:1;max-width:560px;font-size:18px;padding:8px 16px;border-radius:999px;border:2px solid var(--ln);background:var(--in);color:var(--tx);outline:none;transition:border-color .2s,box-shadow .2s}
#q:focus{border-color:var(--ac);box-shadow:0 0 0 4px #3d8bff33}
button,select,input[type=file]{font:inherit;background:var(--el);color:var(--tx);border:1px solid var(--elb);border-radius:8px;padding:6px 12px;cursor:pointer;max-width:200px;transition:background .15s,transform .1s,border-color .15s}
button:hover{background:var(--elh)}button:active{transform:scale(.97)}
.go{background:#1f6f3f;border-color:#2c9a58}.go:hover{background:#27874d}.stop{background:#7a2330;border-color:#a8374a}.stop:hover{background:#93293a}
.ghost{background:transparent}.mini{padding:2px 8px;font-size:12px}.on-btn{background:var(--ac);border-color:var(--ac)}
.seg{display:flex}.seg button{border-radius:0}.seg button:first-child{border-radius:8px 0 0 8px}.seg button:last-child{border-radius:0 8px 8px 0}.seg button.on{background:var(--ac);border-color:var(--ac);color:#fff}
#app{display:grid;grid-template-columns:240px minmax(300px,1fr) 470px 280px;gap:var(--gap);padding:0 10px 10px;min-height:0}
@media(max-width:1300px){#app{grid-template-columns:200px minmax(240px,1fr) 380px 230px}}
.stack{display:flex;flex-direction:column;gap:var(--gap);min-height:0;min-width:0;overflow-y:auto;overflow-x:hidden}.grow{flex:1}
.pnl{background:var(--pn);border:1px solid var(--ln);border-radius:var(--r);display:flex;flex-direction:column;min-height:0;overflow:hidden;box-shadow:var(--sh,0 6px 24px #0005)}
.pnl.grow{min-height:120px}
.pnl>h3{margin:0;padding:8px 14px;font-size:12px;letter-spacing:.08em;text-transform:uppercase;color:var(--h3t);background:var(--hbg,linear-gradient(90deg,var(--h1),var(--h2)));display:flex;justify-content:space-between;align-items:center;min-height:34px}
.scroll{flex:1;overflow:auto;padding:4px;min-height:0}
.pad{padding:10px 12px}
input[type=text],input[type=number],input[type=time],#bf{background:var(--in);color:var(--tx);border:1px solid var(--ln);border-radius:8px;padding:6px 9px;font:inherit;min-width:0}
#bf{margin:8px}
.ver{margin:8px 8px 0;padding:6px 10px;border-radius:8px;background:var(--verbg);color:var(--vert);font-size:13px}
.sec{padding:9px 8px 3px;font-size:11px;color:var(--gd);text-transform:uppercase;letter-spacing:.06em}
.bk{padding:calc(5px*var(--dens,1)) 10px;border-radius:6px;cursor:pointer}.bk:hover{background:var(--el)}.bk.on{background:var(--ac);color:#fff}
.refrow{display:flex;gap:6px;padding:8px;align-items:end;border-top:1px solid var(--ln)}
.refrow label{display:flex;flex-direction:column;font-size:11px;color:var(--mu);gap:2px;flex:1}.refrow input{width:100%}
.ctl{display:grid;grid-template-columns:1fr 1fr;gap:8px;padding:10px}.wide{grid-column:1/-1;padding:9px}
#bFreeze.on-btn{background:#0b6bcb}
.card{display:flex;gap:12px;padding:calc(10px*var(--dens,1)) 12px;border-radius:12px;margin:5px 4px;background:var(--card);border:1px solid var(--cardb);cursor:pointer;transition:transform .12s,background .15s}
.card:hover{transform:translateX(2px);background:var(--cardh)}
.card.on{background:linear-gradient(135deg,var(--air1,#f7c04a),var(--air2,#ea8f2d));color:#1b1205;border-color:var(--air1,#ffd98a)}
.cn{display:flex;flex-direction:column;align-items:center;gap:6px;min-width:66px}.cl{color:var(--gd);font-weight:700;white-space:nowrap}.card.on .cl{color:#4a2c00}
.cb{display:flex;gap:6px}.cb button{width:30px;height:26px;padding:0;border-radius:7px}
.pl{background:#c9302c;border-color:#e05a55;color:#fff}.ct{font-size:calc(var(--fs,14px)*1.15);line-height:1.4}
mark{background:#2f6df6;color:#fff;border-radius:3px;padding:0 2px}.card.on mark{background:#1b1205;color:#ffd98a}
#pvw{padding:10px 10px 0}
#pv{position:relative;width:100%;aspect-ratio:16/9;background:#000;overflow:hidden;border-radius:10px;border:1px solid var(--ln)}
#pv iframe{position:absolute;left:0;top:0;width:1280px;height:720px;border:0;transform-origin:0 0;pointer-events:none}
.bar{display:flex;gap:8px;align-items:center;padding:8px 10px;flex-wrap:wrap}.bar #liveTxt{flex:1;min-width:80px;font-size:13px;color:var(--mu2);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.dot{width:10px;height:10px;border-radius:50%;background:#555;transition:background .2s,box-shadow .2s}.dot.on{background:#e53935;box-shadow:0 0 10px #e53935}
#themes{display:grid;grid-template-columns:repeat(auto-fill,minmax(88px,1fr));gap:8px;padding:6px}
.tt{height:54px;border-radius:9px;border:2px solid transparent;cursor:pointer;position:relative;display:flex;align-items:flex-end;padding:4px 6px;font-size:11px;text-shadow:0 1px 3px #000;transition:transform .15s,border-color .15s;overflow:hidden}
.tt:hover{transform:translateY(-2px) scale(1.04);border-color:var(--gd)}.tt.sel{border-color:var(--ac)}.tt i{position:absolute;top:3px;right:6px;font-style:normal;color:var(--gd)}
.row2{display:grid;grid-template-columns:1.25fr 1fr;gap:10px;height:238px}
.fm label{display:flex;justify-content:space-between;align-items:center;gap:8px;margin:7px 0}.fm{padding:6px 12px}
.pi{display:flex;justify-content:space-between;align-items:center;gap:6px;padding:6px 10px;border-radius:7px;cursor:pointer;font-size:13px}.pi:hover{background:var(--el)}.pi.on{background:var(--ac)}
.bar2{display:flex;gap:6px;padding:8px;border-top:1px solid var(--ln);flex-wrap:wrap}.bar2 button{flex:1;padding:5px 6px}
footer{display:flex;align-items:center;gap:16px;padding:0 16px;color:var(--mu);font-size:12px}#status{color:var(--tx)}

/* ---- Setări: fereastră modernă, dinamică, cu bară laterală & căutare ---- */
#shade{position:fixed;inset:0;background:#040812b8;opacity:0;pointer-events:none;transition:opacity .3s;z-index:20;backdrop-filter:blur(8px)}
#drawer{position:fixed;left:50%;top:50%;width:min(940px,95vw);height:min(710px,89vh);height:min(710px,89dvh);z-index:21;background:var(--pn);border:1px solid var(--ln);border-radius:20px;box-shadow:0 32px 100px #000d,0 0 0 1px #ffffff0d inset;display:flex;flex-direction:column;overflow:hidden;opacity:0;pointer-events:none;transform:translate(-50%,-46%) scale(.92);transition:transform .38s cubic-bezier(.22,1.25,.36,1),opacity .24s}
body.open #shade{opacity:1;pointer-events:auto}
body.open #drawer{opacity:1;pointer-events:auto;transform:translate(-50%,-50%) scale(1)}
.dh{display:flex;justify-content:space-between;align-items:center;gap:12px;padding:12px 18px;background:linear-gradient(90deg,var(--h1),var(--h2));border-bottom:1px solid var(--ln)}
.dh-title{display:flex;align-items:center;gap:10px;font-size:16px;font-weight:700;white-space:nowrap}
.dh-badge{font-size:11px;font-weight:600;padding:2px 8px;border-radius:999px;background:#ffffff14;color:var(--gd)}
#setSearch{flex:1;max-width:290px;padding:6px 14px;border-radius:999px;border:1px solid var(--elb);background:var(--in);color:var(--tx);font:inherit;font-size:13px;outline:none;transition:border-color .2s,box-shadow .2s,max-width .25s}
#setSearch:focus{border-color:var(--ac);box-shadow:0 0 0 3px #3d8bff33;max-width:340px}
.dbody{flex:1;display:grid;grid-template-columns:205px 1fr;min-height:0}
.tabs{position:relative;display:flex;flex-direction:column;gap:4px;padding:12px 10px;border-right:1px solid var(--ln);background:rgba(0,0,0,.16);overflow-y:auto}
.tab{position:relative;z-index:1;display:flex;align-items:center;gap:10px;background:none;border:0;border-radius:11px;padding:10px 12px;color:var(--mu);text-align:left;max-width:none;font-weight:500;transition:color .2s,transform .15s}
.tab:hover{background:rgba(255,255,255,.04);color:var(--tx);transform:translateX(2px)}
.tab.on{color:#fff;font-weight:600;transform:none}
.tab .ico{width:20px;text-align:center;font-size:15px}
.tab .num{margin-left:auto;font-size:10px;opacity:.45;font-family:ui-monospace,monospace}
.ind{position:absolute;left:10px;right:10px;height:38px;background:var(--ac);background:linear-gradient(90deg,var(--ac),color-mix(in srgb,var(--ac) 75%,#000));border-radius:11px;box-shadow:0 4px 14px #0006;box-shadow:0 4px 14px color-mix(in srgb,var(--ac) 40%,transparent);transition:top .32s cubic-bezier(.22,1.25,.36,1),height .25s;pointer-events:none}
#panes{flex:1;overflow-y:auto;padding:18px 24px 28px;scroll-behavior:smooth}
.pane{display:none}
.pane.on,.pane.searching{display:grid;grid-template-columns:1fr 1fr;gap:10px 18px;align-content:start}
.pane.searching{margin-bottom:22px;padding-bottom:18px;border-bottom:1px dashed var(--ln)}
.pane.searching::before{content:attr(data-title);grid-column:1/-1;font-size:12px;font-weight:700;text-transform:uppercase;letter-spacing:.08em;color:var(--gd);margin-bottom:4px}
.pane>div,.pane>.full{grid-column:1/-1}
@media(max-width:760px){
 .dbody{grid-template-columns:1fr;grid-template-rows:auto 1fr}
 .tabs{flex-direction:row;overflow-x:auto;border-right:0;border-bottom:1px solid var(--ln);padding:8px 10px}
 .tab{white-space:nowrap;padding:8px 12px}.tab .num{display:none}.ind{display:none}
 .pane.on,.pane.searching{grid-template-columns:1fr}
}

/* Carduri de setare cu apariție în cascadă */
@keyframes popIn{from{opacity:0;transform:translateY(10px) scale(.98)}to{opacity:1;transform:none}}
.pane.on>*{animation:popIn .32s cubic-bezier(.22,1,.36,1) backwards}
.pane.on>*:nth-child(1){animation-delay:.02s}.pane.on>*:nth-child(2){animation-delay:.04s}
.pane.on>*:nth-child(3){animation-delay:.06s}.pane.on>*:nth-child(4){animation-delay:.08s}
.pane.on>*:nth-child(5){animation-delay:.10s}.pane.on>*:nth-child(6){animation-delay:.12s}
.pane.on>*:nth-child(7){animation-delay:.14s}.pane.on>*:nth-child(8){animation-delay:.16s}
.pane.on>*:nth-child(n+9){animation-delay:.18s}

#panes label.scard{display:flex;justify-content:space-between;align-items:center;gap:12px;margin:0;padding:10px 13px;border-radius:12px;background:var(--card);border:1px solid var(--cardb);transition:border-color .18s,background .18s,transform .15s}
#panes label.scard:hover{border-color:var(--ac);background:var(--cardh)}
#panes label.scard>span{flex:1;font-size:13.5px}
.rng-wrap{display:flex;align-items:center;gap:8px}
.val-pill{min-width:48px;text-align:center;font-size:12px;font-weight:600;font-variant-numeric:tabular-nums;padding:3px 7px;border-radius:7px;background:var(--in);border:1px solid var(--ln);color:var(--gd)}
#panes input[type=color]{width:44px;height:30px;border:1px solid var(--ln);border-radius:8px;background:none;padding:2px;cursor:pointer}
#panes input[type=range]{width:122px;accent-color:var(--ac);cursor:pointer}
#panes input[type=text],#panes input[type=time]{width:175px}
#panes select{max-width:185px}

/* Toggle Switch modern */
input.sw{appearance:none;-webkit-appearance:none;width:42px;height:24px;border-radius:999px;background:var(--in);border:1px solid var(--elb);position:relative;cursor:pointer;transition:background .22s,border-color .22s;flex:none}
input.sw::after{content:'';position:absolute;top:2px;left:2px;width:18px;height:18px;border-radius:50%;background:#9aa8c7;transition:transform .24s cubic-bezier(.34,1.56,.64,1),background .2s}
input.sw:checked{background:var(--ac);border-color:var(--ac)}
input.sw:checked::after{transform:translateX(18px);background:#fff}

/* Galerie tranziții interactive */
.tr-box{background:var(--card);border:1px solid var(--cardb);border-radius:14px;padding:12px 14px;margin-top:4px}
.tr-head{display:flex;justify-content:space-between;align-items:center;margin-bottom:10px;gap:8px}
.tr-head b{font-size:12px;text-transform:uppercase;letter-spacing:.07em;color:var(--gd)}
.tr-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(112px,1fr));gap:7px}
.tr-card{display:flex;align-items:center;gap:7px;padding:8px 10px;border-radius:10px;background:var(--in);border:1px solid var(--ln);color:var(--tx);font-size:12px;cursor:pointer;text-align:left;max-width:none;transition:transform .14s,border-color .18s,background .18s,box-shadow .18s}
.tr-card:hover{transform:translateY(-2px);border-color:var(--gd);background:var(--el)}
.tr-card.sel{background:var(--ac);background:linear-gradient(135deg,var(--ac),color-mix(in srgb,var(--ac) 68%,#000));border-color:#fff5;color:#fff;font-weight:600;box-shadow:0 4px 14px #0006;box-shadow:0 4px 14px color-mix(in srgb,var(--ac) 45%,transparent)}
.tr-card i{font-style:normal;opacity:.85;font-size:13px}

.gal{display:grid;grid-template-columns:repeat(auto-fill,minmax(110px,1fr));gap:10px;margin-bottom:6px}
.pre{height:64px;border-radius:11px;border:2px solid transparent;cursor:pointer;display:flex;align-items:flex-end;padding:5px 8px;font-size:12px;color:#fff;position:relative;text-shadow:0 1px 3px #000;transition:transform .16s,border-color .16s}
.pre:hover{transform:translateY(-2px) scale(1.04);border-color:var(--gd)}
.pre i{position:absolute;top:4px;right:8px;font-style:normal;color:var(--gd)}
.hint{color:var(--mu);font-size:12px;margin:4px 0 8px}.sc{display:block;width:100%;margin-top:6px;text-align:left;max-width:none}
.go,.stop,.pl,.on-btn,.seg button.on{color:#fff}
.pnl{flex:none}.pnl.grow{flex:1 1 0;min-height:140px}
.card.sel{outline:2px solid var(--ac);outline-offset:-2px}
.pair{display:grid;grid-template-columns:1fr 1fr;gap:var(--gap);flex:none}
#pool{display:none}
.tt{color:#fff}
.lrow>span{text-align:right;min-width:0}
.lrow{display:grid;grid-template-columns:22px 1fr 84px 30px 30px 26px 110px 54px;gap:8px;align-items:center;margin:6px 0;padding:6px 10px;border-radius:10px;background:var(--card);border:1px solid var(--cardb);min-width:560px}
.lrow select{max-width:none;padding:4px}.lrow .mini{padding:2px 0}.lrow b{font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.kbrow{display:flex;align-items:center;gap:10px;margin:6px 0;padding:7px 12px;border-radius:10px;background:var(--card);border:1px solid var(--cardb)}.kbrow>span{flex:1}
.kbd{min-width:150px;font-family:ui-monospace,Consolas,monospace;background:var(--in);border:1px solid var(--elb);border-radius:7px;padding:5px 10px;text-align:center}
.kbd.cap{border-color:var(--gd);color:var(--gd);animation:pulse 1s infinite alternate}
@keyframes pulse{from{box-shadow:0 0 0 0 #f5c54244}to{box-shadow:0 0 0 5px #f5c54211}}
.tgal{display:grid;grid-template-columns:repeat(auto-fill,minmax(130px,1fr));gap:10px;margin-bottom:8px}
#panes textarea{width:100%;background:var(--in);color:var(--tx);border:1px solid var(--ln);border-radius:10px;padding:10px;font:12px ui-monospace,Consolas,monospace;resize:vertical;margin:6px 0}
.tth{height:62px;border-radius:11px;border:2px solid transparent;cursor:pointer;display:flex;align-items:flex-end;padding:6px 9px;font-size:12px;color:#fff;text-shadow:0 1px 3px #000;transition:transform .16s,border-color .16s}
.tth:hover{transform:translateY(-2px)}.tth.sel{border-color:var(--gd);box-shadow:0 0 0 2px var(--gd)}
.sub{margin:10px 0 2px;font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:.08em;color:var(--gd)}
@media(max-width:820px){
 html,body{height:auto}
 body{display:block;overflow:visible;min-height:100dvh}
 header{position:sticky;top:0;z-index:10;background:var(--bg);height:54px;gap:8px;padding:0 10px}
 #q{font-size:16px;min-width:0}.logo b{display:none}
 #app{display:flex !important;flex-direction:column;gap:var(--gap);padding:0 8px 104px}
 .stack,.pair{display:contents !important}
 .pnl{height:auto !important;flex:none !important;min-height:0}
 #p-brw{order:1}#p-ctl{order:2;position:fixed;left:8px;right:8px;bottom:8px;bottom:max(8px,env(safe-area-inset-bottom));z-index:6;box-shadow:0 -8px 26px #000b}#p-mon{order:3}#p-ref{order:4}
 #p-srch{order:5}#p-prog{order:6}#p-auto{order:7}#p-hist{order:8}#p-thm{order:9}
 #p-brw .scroll{max-height:55vh;max-height:55dvh}#p-ref .scroll{max-height:240px}#p-thm .scroll,#p-prog .scroll,#p-hist .scroll{max-height:220px}
 #p-ctl>h3{display:none}#p-ctl .ctl{grid-template-columns:repeat(3,1fr);gap:6px;padding:8px}
 #p-ctl .wide{grid-column:span 2;order:-2}#p-ctl .stop{order:-1}
 button,select{min-height:38px}.ct{font-size:15px}
 footer{padding:8px 12px}#hint{display:none}
}
/* ---- Scriptora: brand, bun venit, dialoguri, secțiunea Biblie, fundal pe moduri ---- */
.logo{display:flex;align-items:center;gap:9px;color:var(--tx);letter-spacing:.03em}.logo img{height:30px;width:auto}.logo b{font-weight:700;font-size:18px}
#welcome{position:fixed;inset:0;z-index:50;display:none;align-items:center;justify-content:center;padding:20px;overflow:auto;background:radial-gradient(900px 520px at 50% -5%,var(--glow),transparent),var(--bg)}
#welcome.show{display:flex;animation:wfade .45s ease}#welcome.out{animation:wout .35s ease forwards}
@keyframes wfade{from{opacity:0}to{opacity:1}}@keyframes wout{to{opacity:0}}
.wcard{width:min(540px,100%);text-align:center;background:var(--pn);border:1px solid var(--ln);border-radius:calc(var(--r) + 10px);padding:38px 34px 28px;box-shadow:0 30px 90px #000a;animation:wrise .65s cubic-bezier(.2,.8,.2,1);transition:border-color .2s,box-shadow .2s}
.wcard.drag{border-color:var(--ac);box-shadow:0 0 0 4px #3d8bff33,0 30px 90px #000a}
@keyframes wrise{from{opacity:0;transform:translateY(20px) scale(.97)}to{opacity:1;transform:none}}
.wl{width:118px;height:auto;max-height:118px;object-fit:contain;animation:wfloat 5s ease-in-out infinite;filter:drop-shadow(0 8px 26px #3d8bff66)}
@keyframes wfloat{50%{transform:translateY(-7px)}}
.wcard h1{font-size:27px;margin:16px 0 6px;letter-spacing:.01em}.wsub{color:var(--mu);margin:0 0 22px;font-size:15px}
.wbtn{background:var(--ac);color:#fff;border:0;border-radius:12px;padding:13px 34px;font-size:16px;font-weight:600;max-width:none;box-shadow:0 8px 24px #3d8bff55;transition:transform .15s,box-shadow .15s,filter .15s}
.wbtn:hover{background:var(--ac);filter:brightness(1.12);transform:translateY(-1px)}.wbtn:disabled{opacity:.6;transform:none}
#wbusy{display:none;align-items:center;justify-content:center;gap:10px;margin-top:16px;color:var(--mu)}
.spin{width:18px;height:18px;border-radius:50%;border:3px solid var(--ln);border-top-color:var(--ac);animation:wspin .8s linear infinite}@keyframes wspin{to{transform:rotate(360deg)}}
#werr{display:none;margin-top:16px;padding:11px 13px;border-radius:10px;background:#3a1219;border:1px solid #7a2330;color:#ffd0d6;font-size:13.5px;text-align:left;line-height:1.45}
.wfmt{margin-top:18px;font-size:12.5px;color:var(--mu);line-height:1.55}
.dlgo{position:fixed;inset:0;z-index:60;background:#000a;backdrop-filter:blur(3px);display:flex;align-items:center;justify-content:center;padding:16px;animation:wfade .2s}.dlgo.out{animation:wout .2s forwards}
.dlg{width:min(460px,100%);background:var(--pn);border:1px solid var(--ln);border-radius:calc(var(--r) + 4px);padding:22px;box-shadow:0 24px 70px #000b;animation:wrise .3s cubic-bezier(.2,.8,.2,1)}
.dlg h3{margin:0 0 8px;font-size:18px}.dlg p{margin:0 0 14px;color:var(--mu);line-height:1.5}
.drow{display:flex;gap:8px;justify-content:flex-end;flex-wrap:wrap;margin-top:6px}
.dchoices{display:flex;flex-direction:column;gap:6px;margin:6px 0 14px;max-height:240px;overflow:auto}
.dch{padding:9px 12px;border-radius:10px;border:1px solid var(--ln);cursor:pointer;display:flex;flex-direction:column;transition:border-color .15s,background .15s}
.dch span{font-size:12px;color:var(--mu)}.dch:hover{background:var(--el)}.dch.on{border-color:var(--ac);background:var(--verbg)}
.bcard{background:var(--card);border:1px solid var(--cardb);border-radius:14px;padding:14px 16px;margin:6px 0 12px}
.bcard h4{margin:0 0 10px;font-size:17px}
.bgrid{display:grid;grid-template-columns:max-content 1fr;gap:5px 18px;font-size:13px}.bgrid .k{color:var(--mu)}.bgrid .v{overflow:hidden;text-overflow:ellipsis;word-break:break-word}
.brow{display:flex;gap:8px;flex-wrap:wrap}.brow button{max-width:none}.brow button:disabled{opacity:.45;cursor:not-allowed}
.bmsg{margin:12px 0;padding:10px 12px;border-radius:10px;font-size:13px;line-height:1.45;background:var(--verbg);color:var(--vert);border:1px solid var(--cardb)}
.bmsg.ok{background:#0f3a24;color:#c9f5dc;border-color:#1f6f3f}.bmsg.err{background:#3a1219;color:#ffd0d6;border-color:#7a2330}
.binst{display:flex;align-items:center;gap:10px;padding:9px 12px;border:1px solid var(--cardb);border-radius:10px;margin:6px 0;background:var(--card)}.binst.on{border-color:var(--ac)}
.binst .bit{flex:1;min-width:0}.bi1{font-weight:600}.bi2{font-size:12px;color:var(--mu)}
.badge{background:var(--ac);color:#fff;border-radius:999px;padding:2px 10px;font-size:12px}
.bgseg{width:100%;margin-bottom:8px}.bgseg button{flex:1;max-width:none}
.tgt{display:flex;gap:4px;align-items:center}.tgt .mini.on{background:var(--ac);border-color:var(--ac);color:#fff}
</style>
<header><span class="logo"><img src="/logo.png" alt=""><b>Scriptora</b></span>
<input id="q" autofocus autocomplete="off" spellcheck="false" placeholder="ps 23 1 · 1cor13.4 · is 5 3 · sau cuvinte cheie">
<button class="ghost" id="bSet">⚙ Setări</button></header>
<div id="app">
<div class="stack" id="s0">
 <section class="pnl" id="p-ref"><h3>Referință</h3><div class="ver">✓ <span id="verName">—</span></div>
  <input id="bf" placeholder="Filtru cărți…"><div class="scroll" id="books"></div>
  <div class="refrow"><label>Capitol<input id="nch" type="number" min="1" value="1"></label><label>Verset<input id="nv" type="number" min="1" value="1"></label><button class="go" id="bView">Afișează</button></div></section>
 <section class="pnl" id="p-ctl"><h3>Control</h3><div class="ctl"><button id="bPrev">▲ Anterior</button><button id="bNext">▼ Următor</button>
  <button id="bFreeze">❄ Freeze</button><button class="stop" id="bHide">■ Ascunde</button><button class="go wide" id="bShow">▶ Proiectează</button></div></section></div>
<div class="stack" id="s1"><section class="pnl" id="p-brw"><h3><span id="vh">Versete</span><span><button class="mini" id="cPrev">‹ Cap.</button> <button class="mini" id="cNext">Cap. ›</button></span></h3><div class="scroll" id="list"></div></section></div>
<div class="stack" id="s2">
 <section class="pnl" id="p-mon"><h3>Monitor</h3><div id="pvw"><div id="pv"><iframe src="/live" scrolling="no"></iframe></div></div>
  <div class="bar"><span class="dot" id="dot"></span><span id="liveTxt">Ascuns</span>
  <div class="seg" title="Când nu e verset pe ecran"><button id="sClock">🕒 Ceas</button><button id="sBlack">⬛ Black</button></div><button id="bLive">⛶ /live</button></div></section>
 <section class="pnl" id="p-thm"><h3><span>Teme și fundaluri</span><span class="tgt"><button class="mini on" id="tgMain" title="Fundalul folosit când se afișează un verset">Afișare</button><button class="mini" id="tgIdle" title="Fundalul folosit când nu e afișat nimic">Idle</button><button class="mini" id="bMore">⚙ Mai multe</button></span></h3><div class="scroll"><div id="themes"></div></div></section>
 
  <section class="pnl" id="p-srch"><h3>Căutare</h3><div class="fm"><input type="text" id="sq" style="width:100%" placeholder="cuvinte…">
   <label>Interval <select id="sr"><option value="bible">Biblia</option><option value="ot">V. Testament</option><option value="nt">N. Testament</option><option value="book">Cartea curentă</option></select></label>
   <label>Cu diacritice <input type="checkbox" id="sa"></label><label>Cuvinte întregi <input type="checkbox" id="sw"></label><label>Wildcards * ? <input type="checkbox" id="sx"></label>
   <button class="go" id="bSearch" style="width:100%">Caută</button></div></section>
  <section class="pnl" id="p-hist"><h3>Istoric</h3><div class="scroll" id="hist"></div></section></div>
<div class="stack" id="s3">
 <section class="pnl" id="p-prog"><h3>Program</h3><div class="scroll" id="prog"></div>
  <div class="bar2"><button id="pAdd">Adaugă</button><button id="pNew">Nou</button><button id="pLoad">Încarcă</button><button id="pSave">Salvează</button></div><input type="file" id="pFile" accept=".json" hidden></section>
 <section class="pnl" id="p-auto"><h3>AutoPlay</h3><div class="fm">
  <label>Durată (secunde) <input type="number" id="apDur" min="1" value="8" style="width:70px"></label>
  <label>Buclă continuă <input type="checkbox" id="apLoop" checked></label><label>Amestecă versetele <input type="checkbox" id="apShuf"></label>
  <label>Stil tranziție <select id="apTr" data-s="transition"></select></label>
  <label>Tranziție (ms) <input type="range" min="0" max="2000" step="50" data-s="fade"></label>
  <button class="go" id="apPlay" style="width:100%">▶ Play</button></div></section></div></div>
<div id="pool"></div>
<div id="welcome"><div class="wcard" id="wcard">
 <img class="wl" src="/logo.png" alt="Scriptora">
 <h1>Bine ai venit în Scriptora</h1>
 <p class="wsub">Pentru a începe, importă Biblia pe care dorești să o folosești.</p>
 <button class="wbtn" id="wimp">Importă Biblia</button>
 <input type="file" id="wfile" accept=".xml,application/xml,text/xml" hidden>
 <div id="wbusy"><i class="spin"></i><span>Se validează și se importă Biblia…</span></div>
 <div id="werr" role="alert"></div>
 <div class="wfmt"><b>Format acceptat:</b> Zefania XML (.xml), cu toate cele 66 de cărți. Poți trage fișierul direct în această fereastră. Biblia se păstrează pe acest calculator și o poți schimba oricând din Setări → Biblie.</div>
</div></div>

<footer><span id="status"></span><span id="hint"></span></footer>
<div id="shade"></div>
<div id="drawer">
 <div class="dh"><div class="dh-title"><span>⚙ Setări</span><span class="dh-badge" id="tabBadge">Afișare</span></div>
  <input id="setSearch" type="search" placeholder="🔍 Caută în setări…"><button id="dx">✕</button></div>
 <div class="dbody"><div class="tabs" id="tabs"><span class="ind"></span></div><div id="panes"></div></div>
</div>
<script>
const $=s=>document.querySelector(s),q=$('#q'),norm=s=>s.normalize('NFD').replace(/[\u0300-\u036f]/g,'').toLowerCase();
const api=async(u,o)=>(await fetch(u,o)).json();
const post=o=>api('/api/state',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(o)});
const mk=(t,c,x)=>{const e=document.createElement(t);if(c)e.className=c;if(x!==undefined)e.textContent=x;return e};
const say=m=>{$('#status').textContent=m};
const ls={get:k=>{try{return JSON.parse(localStorage.getItem(k))}catch(e){return null}},set:(k,v)=>{try{localStorage.setItem(k,JSON.stringify(v))}catch(e){}}};
let books=[],bk=null,mode='chapter',cur=null,items=[],idx=-1,last={visible:false,label:'',text:''},frozen=false,mediaFiles=[],tk='';
let prog=ls.get('prog')||[],hist=ls.get('hist')||[],ap={t:null,i:-1,k:-1,order:[]};
const FONTS=[['Georgia, serif','Georgia'],['system-ui, sans-serif','Sistem'],["'Times New Roman', serif",'Times'],['Arial, sans-serif','Arial'],["'Courier New', monospace",'Courier']];
const POS=[['c','Centru'],['tl','Stânga sus'],['tr','Dreapta sus'],['bl','Stânga jos'],['br','Dreapta jos'],['bc','Jos centru']];
const CORN=[['tl','Stânga sus'],['tr','Dreapta sus'],['bl','Stânga jos'],['br','Dreapta jos']];
const TRANS=[
 ['fade','Fade','◐'],
 ['slide-up','Slide sus','↑'],
 ['slide-down','Slide jos','↓'],
 ['slide-left','Slide stânga','←'],
 ['slide-right','Slide dreapta','→'],
 ['push-up','Push sus','⤒'],
 ['push-left','Push stânga','⇤'],
 ['push-right','Push dreapta','⇥'],
 ['zoom-in','Zoom in','⊕'],
 ['zoom-out','Zoom out','⊖'],
 ['pop','Pop elastic','✦'],
 ['shrink','Shrink','⊡'],
 ['blur','Blur','◌'],
 ['blur-zoom','Blur + Zoom','◎'],
 ['reveal-h','Reveal oriz.','↔'],
 ['reveal-v','Reveal vert.','↕'],
 ['cinema','Cinema','▬'],
 ['flip-x','Flip 3D X','⇅'],
 ['flip-y','Flip 3D Y','⇄'],
 ['tilt','Tilt 3D','◰'],
 ['rotate','Rotate','↻'],
 ['swing','Swing',' pendulum'],
 ['drop','Drop','⤓'],
 ['none','Fără','⊘']
];
TRANS.forEach(([v,x])=>{const op=mk('option','',x);op.value=v;$('#apTr').append(op)});
const UNITS={margin:'%',maxFont:'vh',fade:' ms',animSpeed:'×',angle:'°',overlay:'',clockSize:'vh',titleSize:'vh',tickSpeed:'',logoSize:'vh',fs:' px',radius:' px',gap:' px'};
const TABS=[
 {t:'Afișare',ico:'🖥',post:['transitions','screens'],items:[
  ['aspect','Raport ecran (previzualizare)','select',[['16/9','16:9'],['16/10','16:10'],['4/3','4:3'],['21/9','21:9']]],
  ['margin','Margini ecran','range',[0,20,1]],['align','Aliniere text','select',[['center','Centru'],['left','Stânga'],['right','Dreapta']]],
  ['maxFont','Mărime maximă font','range',[4,16,1]],['idleMode','Când nu e verset','select',[['clock','Ceas / widgeturi'],['black','Black screen']]],
  ['fade','Durată tranziție','range',[100,2000,50]]]},
 {t:'Fundal',ico:'🌌',pre:'gallery',items:[
  ['bgType','Tip fundal','select',[['solid','Culoare'],['gradient','Gradient'],['animated','Animat'],['media','Imagine/video/GIF']]],
  ['anim','Animație fundal','select',[['aurora','Aurora'],['shift','Gradient viu'],['stars','Stele'],['bokeh','Bokeh']]],
  ['animSpeed','Viteză animație','range',[0.2,3,0.1]],['color1','Culoare 1','color'],['color2','Culoare 2','color'],['color3','Culoare accent','color'],
  ['angle','Unghi gradient','range',[0,360,5]],['media','Fișier media','media'],['media','Încarcă fișier','upload'],['overlay','Întunecare (overlay)','range',[0,0.9,0.05]]]},
 {t:'Text',ico:'🔤',items:[['fontFamily','Font verset','select',FONTS],['textColor','Culoare text','color'],['labelColor','Culoare referință','color'],['showLabel','Referință vizibilă','check']]},
 {t:'Ceas',ico:'🕒',items:[
  ['clockStyle','Stil ceas','select',[['digital','Digital'],['analog','Analogic']]],['format24','Format 24 de ore','check'],['showSeconds','Arată secundele','check'],
  ['blinkColon','Două puncte pâlpâitoare','check'],['clockSize','Mărime ceas','range',[8,40,1]],['clockColor','Culoare ceas','color'],
  ['clockFont','Font ceas','select',[['','Ca textul'],...FONTS]],['clockPos','Poziție ceas','select',POS],
  ['showDate','Arată data','check'],['dateStyle','Format dată','select',[['long','Lung'],['short','Scurt'],['num','Numeric']]]]},
 {t:'Widgeturi',ico:'🧩',items:[
  ['title','Mesaj deasupra ceasului','text'],['titleSize','Mărime mesaj','range',[2,14,1]],
  ['cdOn','Numărătoare inversă','check'],['cdTime','Ora țintă','time'],['cdLabel','Etichetă','text'],
  ['tickOn','Banner derulant','check'],['tickText','Text banner','text'],['tickSpeed','Viteză banner','range',[1,10,1]],
  ['logoOn','Logo','check'],['logoFile','Fișier logo','media'],['logoFile','Încarcă logo','upload'],['logoPos','Colț logo','select',CORN],['logoSize','Mărime logo','range',[4,30,1]]]}];
const PRE=[
 {n:'Noapte',s:{bgType:'gradient',color1:'#0b1d3a',color2:'#000000'}},{n:'Aur',s:{bgType:'gradient',color1:'#3a2a0b',color2:'#0c0802'}},
 {n:'Pădure',s:{bgType:'gradient',color1:'#0f3a2a',color2:'#030d09'}},{n:'Vișiniu',s:{bgType:'gradient',color1:'#3a0f1e',color2:'#0d0307'}},
 {n:'Negru',s:{bgType:'solid',color1:'#000000',color2:'#000000'}},{n:'Aurora ▶',s:{bgType:'animated',anim:'aurora',color1:'#050b1a',color2:'#2a6cff',color3:'#19c9a5'}},
 {n:'Stele ▶',s:{bgType:'animated',anim:'stars',color1:'#050816',color2:'#0b1d3a',color3:'#ffffff'}},{n:'Bokeh ▶',s:{bgType:'animated',anim:'bokeh',color1:'#1a0b2e',color2:'#0b0b1a',color3:'#f5c542'}},
 {n:'Viu ▶',s:{bgType:'animated',anim:'shift',color1:'#0b1d3a',color2:'#3d1f6b',color3:'#0f6b6b'}}];
function fmtUnit(k,v){return v+(UNITS[k]??'')}
function ctl([k,l,t,o]){const lab=mk('label','scard');lab.append(mk('span','',l));let e;
 if(t==='upload'){e=mk('input');e.type='file';e.accept='image/*,video/*';
  e.onchange=async ev=>{const fd=new FormData();fd.append('file',ev.target.files[0]);const r=await api('/api/upload',{method:'POST',body:fd});await loadMedia();post({settings:{[k]:r.name}})};lab.append(e);return lab}
 if(t==='select'){e=mk('select');o.forEach(([v,x])=>{const op=mk('option','',x);op.value=v;e.append(op)});e.dataset.s=k;lab.append(e);return lab}
 if(t==='media'){e=mk('select','mediaSel');e.dataset.s=k;lab.append(e);return lab}
 if(t==='check'){e=mk('input','sw');e.type='checkbox';e.dataset.s=k;lab.append(e);return lab}
 if(t==='range'){const w=mk('div','rng-wrap'),p=mk('span','val-pill','—');e=mk('input');e.type='range';e.min=o[0];e.max=o[1];e.step=o[2]||1;e.dataset.s=k;
  e.addEventListener('input',()=>{p.textContent=fmtUnit(k,e.value)});w.append(e,p);lab.append(w);return lab}
 e=mk('input');e.type={color:'color',text:'text',time:'time'}[t];e.dataset.s=k;lab.append(e);return lab}
function gallery(){const g=mk('div','gal');
 PRE.forEach(p=>{const d=mk('div','pre',p.n),s=p.s;d.style.background=`linear-gradient(160deg,${s.color1},${s.color2})`;
  if(s.bgType==='animated')d.append(mk('i','','✦'));d.onclick=()=>{post({settings:{angle:160,...s}});q.focus()};g.append(d)});return g}
function triggerPreview(tr){
 post({settings:{transition:tr}});
 const f=ifr.contentWindow;
 if(f&&f.previewTransition)f.previewTransition(tr);
}
function transitionsBox(){const box=mk('div','tr-box full'),hd=mk('div','tr-head'),grid=mk('div','tr-grid'),btn=mk('button','mini','▶ Testează');
 hd.append(mk('b','','Stil tranziție (click = aplică + previzualizare)'),btn);
 btn.onclick=()=>{const curTr=document.querySelector('.tr-card.sel')?.dataset.tr||'fade';triggerPreview(curTr)};
 TRANS.forEach(([id,name,ic])=>{const c=mk('button','tr-card');c.type='button';c.dataset.tr=id;
  c.append(mk('i','',ic===' pendulum'?'◡':ic),mk('span','',name));
  c.onclick=()=>{document.querySelectorAll('.tr-card').forEach(x=>x.classList.toggle('sel',x.dataset.tr===id));triggerPreview(id)};
  grid.append(c)});
 box.append(hd,grid);return box}
function screens(){const w=mk('div','full'),box=mk('div'),b=mk('button','','🖥 Detectează ecrane');
 b.onclick=async()=>{box.textContent='';if(!window.getScreenDetails){box.textContent='Cere Chrome/Edge 100+. Alternativ: --app + regulă de fereastră.';return}
  try{const d=await getScreenDetails();d.screens.forEach((s,i)=>{const x=mk('button','sc',(s.label||'Ecran '+(i+1))+' · '+s.width+'×'+s.height+(s.isPrimary?' ★':''));
   x.onclick=()=>window.open('/live','bsLive',`left=${s.availLeft},top=${s.availTop},width=${s.availWidth},height=${s.availHeight}`);box.append(x)})}catch(e){box.textContent='Permisiune refuzată.'}};
 w.append(mk('p','hint','Deschide /live direct pe ecranul dorit, apoi dublu-click pentru fullscreen.'),b,box);return w}
let tabI=0;
function openTab(i){tabI=i;$('#setSearch').value='';filterSettings('');
 const tb=$('#tabs'),btns=[...tb.querySelectorAll('.tab')];btns.forEach((b,j)=>b.classList.toggle('on',i===j));
 [...$('#panes').children].forEach((p,j)=>{p.classList.remove('searching');p.classList.toggle('on',i===j)});
 const b=btns[i],n=tb.querySelector('.ind');
 if(b&&n){n.style.top=b.offsetTop+'px';n.style.height=b.offsetHeight+'px'}
 $('#tabBadge').textContent=TABS[i]?.t||''}
function filterSettings(raw){const f=norm(raw.trim()),panes=[...$('#panes').children];
 if(!f){panes.forEach((p,j)=>{p.classList.remove('searching');p.classList.toggle('on',j===tabI);
  p.querySelectorAll('label.scard,.tr-box,.gal,.lrow,.kbrow,.tgal,.sub,.bcard,.binst,.brow,.bmsg').forEach(el=>el.style.display='')});return}
 $('#tabBadge').textContent='Căutare: „'+raw.trim()+'”';
 panes.forEach(p=>{p.classList.remove('on');let hits=0;
  p.querySelectorAll('label.scard,.lrow,.kbrow,.binst').forEach(el=>{const ok=norm(el.textContent).includes(f);el.style.display=ok?'':'none';if(ok)hits++});
  p.querySelectorAll('.tr-box,.gal,.tgal,.sub,.bcard,.brow,.bmsg').forEach(el=>{const ok=norm(el.textContent).includes(f);el.style.display=ok?'':'none';if(ok)hits++});
  p.classList.toggle('searching',hits>0)})}
$('#setSearch').oninput=e=>filterSettings(e.target.value);
function drawer(o){document.body.classList.toggle('open',o);if(o){refreshLib();setTimeout(()=>{openTab(tabI);$('#setSearch').focus()},50)}else q.focus()}
const KEYS=['--bg','--pn','--ln','--ac','--gd','--tx','--mu','--in','--el','--elh','--elb','--h1','--h2','--h3t','--card','--cardb','--cardh','--verbg','--vert','--glow','--mu2'];
const THEMES={
 noapte:{n:'Albastru noapte',v:['#0a1120','#101a2f','#22314f','#3d8bff','#f5c542','#e6ebf5','#8190ae','#0a1120','#1b2b4b','#25396a','#2c4170','#1b3a76','#14264a','#cfe0ff','#14213b','#1d2d4d','#192b4d','#0d2a52','#bcd7ff','#14254a','#b9c3d9']},
 amoled:{n:'Negru AMOLED',v:['#000000','#0b0b0b','#262626','#3d8bff','#f5c542','#eeeeee','#8a8a8a','#000000','#1a1a1a','#2a2a2a','#333333','#1a1a1a','#0b0b0b','#dddddd','#121212','#222222','#1b1b1b','#101010','#cfd8ff','#111111','#b0b0b0']},
 violet:{n:'Violet',v:['#120b22','#1a1233','#3a2a66','#9b6bff','#ffcf5c','#eee9ff','#9a8fc4','#0e0820','#2a1f4d','#3a2c6a','#4a3a82','#4a2f9a','#2a1a5c','#e3d8ff','#231a45','#33265e','#2c2155','#2a1a5c','#d8c9ff','#2a1a5c','#c9bfe8']},
 padure:{n:'Verde pădure',v:['#08140f','#0f2119','#1f4033','#2fbf7a','#f0c850','#e6f3ec','#7fa393','#07100b','#17342a','#1f4a3b','#2a5c49','#1d6b4a','#11402d','#d4f5e4','#12281f','#1b3a2d','#183327','#11402d','#bff0d8','#0f3a28','#a9cdbb']},
 visiniu:{n:'Vișiniu',v:['#170a0d','#241015','#4a1f2a','#e5484d','#f5b942','#f6e9ea','#b08990','#12070a','#3a1822','#4e2230','#62303e','#8a2a3a','#4e1621','#ffd9de','#2d1219','#44202a','#381823','#4e1621','#ffc9d0','#3a1018','#d9b4ba']},
 luminos:{n:'Luminos',l:1,v:['#edf1f8','#ffffff','#cdd6e6','#2f6df6','#b7791f','#1b2540','#66738f','#f4f7fc','#e6ecf7','#d7e1f3','#c3cfe6','#dbe7ff','#c7d8fb','#1c3566','#f4f7fc','#dbe3f1','#e9eefa','#dbe7ff','#1c3566','#ffffff','#4d5a78']}};
const hx=h=>[1,3,5].map(i=>parseInt(h.slice(i,i+2),16));
const mix=(a,b,t)=>{const x=hx(a),y=hx(b);return '#'+x.map((v,i)=>Math.round(v+(y[i]-v)*t).toString(16).padStart(2,'0')).join('')};
const isLight=h=>{const[r,g,b]=hx(h);return (r*299+g*587+b*114)/1000>150};
function derive([bg,pn,ac,gd,tx,hd],o){const L=isLight(bg),h3=L?mix(hd,'#000000',.65):mix(tx,ac,.15),h2=mix(hd,bg,.45);
 const v=[bg,pn,mix(pn,tx,.16),ac,gd,tx,mix(tx,bg,.45),L?mix(pn,bg,.4):mix(bg,'#000000',.25),mix(pn,tx,.10),mix(pn,tx,.18),mix(pn,tx,.24),hd,h2,h3,
  mix(pn,tx,.05),mix(pn,tx,.11),mix(pn,tx,.08),h2,L?h3:mix(tx,ac,.3),L?'#ffffff':mix(bg,ac,.18),mix(tx,bg,.25)];
 if(o)Object.entries(o).forEach(([k,c])=>{v[KEYS.indexOf(k)]=c});return{l:L,v}}
const NEWT={ardezie:['Ardezie',['#0f1419','#171d25','#6aa9ff','#e8c36a','#dfe6ee','#2b3a4d']],ocean:['Ocean',['#06151a','#0c2229','#20c5d6','#ffd166','#e2f4f6','#0f5766']],
 apus:['Apus',['#1a0f0a','#2a1810','#ff7a3d','#ffc857','#fbeee4','#8a3a1c']],cafea:['Cafea',['#140e0a','#1f1610','#c58b55','#e8c07a','#f1e6da','#5a3b24']],
 nord:['Nord',['#242933','#2e3440','#88c0d0','#ebcb8b','#eceff4','#434c5e']],dracula:['Dracula',['#1e1f29','#282a36','#bd93f9','#f1fa8c','#f8f8f2','#44475a']],
 solarized:['Solarized',['#002b36','#073642','#268bd2','#b58900','#eee8d5','#0e4a59']],sakura:['Sakura (luminos)',['#fbeef2','#ffffff','#e0457b','#b5651d','#3a1f2b','#f7cfdc']],
 sepia:['Sepia (luminos)',['#efe6d3','#faf4e6','#a8602a','#8a5a12','#3b2f1e','#e6d5b0']],
 contrast:['Contrast ridicat',['#000000','#000000','#1ea7ff','#ffe14d','#ffffff','#1a1a1a'],{'--ln':'#ffffff','--elb':'#ffffff'}]};
Object.entries(NEWT).forEach(([id,[n,b,o]])=>{const d=derive(b,o);THEMES[id]={n,l:d.l?1:0,v:d.v}});
Object.values(THEMES).forEach(T=>{T.b=[T.v[0],T.v[1],T.v[3],T.v[4],T.v[5],T.v[11]]});
const PANELS=[['ref','Referință'],['ctl','Control'],['brw','Versete (Browser)'],['mon','Monitor'],['thm','Teme și fundaluri'],['srch','Căutare'],['hist','Istoric'],['prog','Program'],['auto','AutoPlay']];
const GROW={ref:1,brw:1,thm:1,prog:1};
const ACT=[['focusSearch','Focalizează bara de căutare'],['search','Caută referința (în bara de căutare)'],['show','Afișează (proiectează) selecția'],['hide','Anulează prezentarea (ascunde)'],['prev','Verset anterior'],['next','Verset următor'],['prevChap','Capitol anterior'],['nextChap','Capitol următor'],['freeze','Freeze'],['resync','Resincronizare /live'],['settings','Deschide / închide setările']];
const dp=(col,o,h=0,half=0)=>({col,o,h,vis:1,half});
const DEF_UI={theme:'noapte',custom:null,bgTarget:'main',accent:'',radius:14,gap:10,fs:14,ff:'',dens:'1',headStyle:'gradient',shadow:true,autoProject:false,navMode:'ifVisible',clickProject:true,autoFocus:true,
 kb:{focusSearch:'Ctrl+K',search:'Enter',show:'Ctrl+Enter',hide:'Escape',prev:'ArrowUp',next:'ArrowDown',prevChap:'PageUp',nextChap:'PageDown',freeze:'F6',resync:'F5',settings:'F10'},
 layout:{cols:[240,0,470,280],p:{ref:dp(0,0),ctl:dp(0,10),brw:dp(1,0),mon:dp(2,0),thm:dp(2,10),srch:dp(2,20,238,1),hist:dp(2,30,238,1),prog:dp(3,0),auto:dp(3,10)}}};
function mergeUI(u){u=u||{};const L=u.layout||{};
 return{...DEF_UI,...u,kb:{...DEF_UI.kb,...(u.kb||{})},layout:{cols:(L.cols&&L.cols.length===4?L.cols:DEF_UI.layout.cols).slice(),
  p:Object.fromEntries(PANELS.map(([id])=>[id,{...DEF_UI.layout.p[id],...((L.p||{})[id]||{})}]))}}}
let UI=mergeUI({}),uiTimer=0,kbNote='',capA=null;const REDRAW=[],PEL={};
PANELS.forEach(([id])=>{PEL[id]=$('#p-'+id)});
const redrawAll=()=>REDRAW.forEach(f=>f());
function saveUI(){clearTimeout(uiTimer);uiTimer=setTimeout(()=>{uiTimer=0;post({settings:{ui:UI}})},250)}
const pretty=c=>c?c.replace('ArrowUp','↑').replace('ArrowDown','↓').replace('ArrowLeft','←').replace('ArrowRight','→').replace('Escape','Esc'):'—';
function combo(e){const k=e.key;if(['Control','Shift','Alt','Meta'].includes(k))return '';
 return[e.ctrlKey&&'Ctrl',e.altKey&&'Alt',e.metaKey&&'Meta',e.shiftKey&&'Shift',k===' '?'Space':k.length===1?k.toUpperCase():k].filter(Boolean).join('+')}
function curTheme(){return UI.theme==='custom'&&UI.custom?derive(UI.custom.b):(THEMES[UI.theme]||THEMES.noapte)}
function curBase(){return(UI.theme==='custom'&&UI.custom?UI.custom.b:(THEMES[UI.theme]||THEMES.noapte).b).slice()}
function applyTheme(){const T=curTheme(),r=document.documentElement.style;
 KEYS.forEach((k,i)=>r.setProperty(k,T.v[i]));if(UI.accent)r.setProperty('--ac',UI.accent);
 r.setProperty('--r',UI.radius+'px');r.setProperty('--gap',UI.gap+'px');r.colorScheme=T.l?'light':'dark';
 r.setProperty('--fs',UI.fs+'px');r.setProperty('--ff',UI.ff||'"Segoe UI",system-ui,-apple-system,sans-serif');r.setProperty('--dens',parseFloat(UI.dens)||1);
 r.setProperty('--air1',mix(T.v[4],'#ffffff',.25));r.setProperty('--air2',mix(T.v[4],'#000000',.12));
 r.setProperty('--hbg',UI.headStyle==='flat'?'var(--h2)':UI.headStyle==='none'?'transparent':'linear-gradient(90deg,var(--h1),var(--h2))');
 r.setProperty('--sh',UI.shadow?'0 6px 24px #0005':'none')}
let lsk='';
function groupsOf(){const L=UI.layout;return[0,1,2,3].map(c=>PANELS.map(p=>p[0]).filter(id=>L.p[id].col===c&&L.p[id].vis).sort((a,b)=>L.p[a].o-L.p[b].o))}
function applyLayout(){const L=UI.layout,G=groupsOf(),sk=JSON.stringify([G,G.map(g=>g.map(id=>L.p[id].half))]);
 if(sk!==lsk){lsk=sk;[0,1,2,3].forEach(c=>{$('#s'+c).textContent=''});$('#pool').textContent='';
  PANELS.forEach(([id])=>{if(!L.p[id].vis)$('#pool').append(PEL[id])});
  G.forEach((ids,c)=>{const s=$('#s'+c);for(let i=0;i<ids.length;i++){const a=ids[i],b=ids[i+1];
   if(b&&L.p[a].half&&L.p[b].half){const pr=mk('div','pair');pr.dataset.a=a;pr.dataset.b=b;pr.append(PEL[a],PEL[b]);s.append(pr);i++}else s.append(PEL[a])}})}
 PANELS.forEach(([id])=>{const P=L.p[id],el=PEL[id],ip=el.parentElement.classList.contains('pair');
  el.style.height=ip?'100%':P.h?P.h+'px':'';el.style.flex=!ip&&P.h?'none':'';el.classList.toggle('grow',!ip&&!P.h&&!!GROW[id])});
 document.querySelectorAll('.pair').forEach(pr=>{pr.style.height=(Math.max(L.p[pr.dataset.a].h,L.p[pr.dataset.b].h)||260)+'px'});
 [0,1,2,3].forEach(c=>{$('#s'+c).style.display=G[c].length?'flex':'none'});
 const used=G.map(g=>g.length>0),fx=used[1]?1:used.indexOf(true);
 $('#app').style.gridTemplateColumns=[0,1,2,3].filter(i=>used[i]).map(i=>i===fx?'minmax(260px,1fr)':L.cols[i]+'px').join(' ')}
function updateHint(){const k=UI.kb;$('#hint').textContent=[pretty(k.search)+' caută',pretty(k.show)+' afișează',pretty(k.prev)+'/'+pretty(k.next)+' verset',pretty(k.hide)+' ascunde',pretty(k.settings)+' setări'].join(' · ')+' · /live: dublu-click = fullscreen'}
function applyAll(){applyTheme();applyLayout();updateHint()}
function reg(fn){const h=mk('div'),d=()=>{h.textContent='';h.append(fn())};REDRAW.push(d);d();return h}
function uc(l,t,k,o){const lab=mk('label','scard');lab.append(mk('span','',l));let e;
 if(t==='select'){e=mk('select');o.forEach(([v,x])=>{const op=mk('option','',x);op.value=v;e.append(op)});e.value=UI[k];
  const f=()=>{UI[k]=e.value;applyAll();saveUI()};e.addEventListener('change',f);lab.append(e);return lab}
 if(t==='check'){e=mk('input','sw');e.type='checkbox';e.checked=!!UI[k];
  const f=()=>{UI[k]=e.checked;applyAll();saveUI()};e.addEventListener('change',f);lab.append(e);return lab}
 if(t==='range'){const w=mk('div','rng-wrap'),p=mk('span','val-pill',fmtUnit(k,UI[k]));e=mk('input');e.type='range';e.min=o[0];e.max=o[1];e.step=o[2]||1;e.value=UI[k];
  const f=()=>{UI[k]=Number(e.value);p.textContent=fmtUnit(k,e.value);applyAll();saveUI()};e.addEventListener('input',f);w.append(e,p);lab.append(w);return lab}
 e=mk('input');e.type=t;e.value=UI[k];
 const f=()=>{UI[k]=e.value;applyAll();saveUI()};e.addEventListener('input',f);lab.append(e);return lab}
function themeTab(){const w=mk('div'),g=mk('div','tgal'),ta=mk('textarea'),ex=mk('button','','Exportă tema curentă'),im=mk('button','','Importă din text');
 w.append(mk('div','sub','Teme gata făcute'),g);
 const add=(id,n,v,l)=>{const d=mk('div','tth'+(UI.theme===id?' sel':''),n);d.style.background=`linear-gradient(135deg,${v[0]} 0 38%,${v[11]} 38% 68%,${v[3]} 68%)`;
  if(l){d.style.color='#1b2540';d.style.textShadow='none'}d.onclick=()=>{UI.theme=id;UI.accent='';applyAll();saveUI();redrawAll()};g.append(d)};
 if(UI.custom){const T=derive(UI.custom.b);add('custom','✎ Personalizată',T.v,T.l)}
 Object.entries(THEMES).forEach(([id,T])=>add(id,T.n,T.v,T.l));
 w.append(mk('div','sub','Personalizează – alege-ți culorile'));const b0=curBase();
 ['Fundal pagină','Panouri','Accent','Evidențiere (versetul pe ecran)','Text','Antet panouri'].forEach((nm,i)=>{const l=mk('label','scard'),e=mk('input');l.append(mk('span','',nm));e.type='color';e.value=b0[i];
  e.oninput=()=>{const b=curBase();b[i]=e.value;UI.custom={b};UI.theme='custom';UI.accent='';applyAll();saveUI()};e.onchange=()=>redrawAll();l.append(e);w.append(l)});
 w.append(mk('div','sub','Partajare'),ta,ex,document.createTextNode(' '),im);ta.rows=3;ta.placeholder='Exportă aici tema ta sau lipește una primită…';
 ex.onclick=()=>{ta.value=JSON.stringify({nume:curTheme().n||'Personalizată',culori:curBase()});ta.select()};
 im.onclick=()=>{try{const d=JSON.parse(ta.value),c=d.culori||d.b;if(!Array.isArray(c)||c.length!==6||!c.every(x=>/^#[0-9a-f]{6}$/i.test(x)))throw 0;
  UI.custom={b:c.map(x=>x.toLowerCase())};UI.theme='custom';UI.accent='';applyAll();saveUI();redrawAll()}catch(e){ta.value='Format invalid. Exemplu: {"culori":["#0a1120","#101a2f","#3d8bff","#f5c542","#e6ebf5","#1b3a76"]}'}};
 return w}
function aspectTab(){const w=mk('div'),al=mk('label','scard'),acc=mk('input'),rs=mk('button','mini','↺');
 w.append(mk('div','sub','Text și densitate'),uc('Mărime text interfață','range','fs',[11,20,1]),
  uc('Font interfață','select','ff',[['','Implicit (sistem)'],['Georgia, serif','Georgia'],['"Trebuchet MS", sans-serif','Trebuchet'],['Verdana, sans-serif','Verdana'],['"Courier New", monospace','Monospace']]),
  uc('Densitate liste','select','dens',[['0.6','Compact'],['1','Normal'],['1.4','Aerisit']]),
  mk('div','sub','Panouri'),uc('Antet panouri','select','headStyle',[['gradient','Gradient'],['flat','Culoare plată'],['none','Fără fundal']]),
  uc('Umbre sub panouri','check','shadow'),uc('Rotunjire colțuri','range','radius',[0,28,1]),uc('Spațiu între panouri','range','gap',[0,24,1]),mk('div','sub','Accent'));
 al.append(mk('span','','Culoare accent (suprascrie tema)'));acc.type='color';acc.value=UI.accent||curTheme().v[3];
 acc.oninput=()=>{UI.accent=acc.value;applyAll();saveUI()};rs.title='Revino la accentul temei';rs.onclick=()=>{UI.accent='';applyAll();saveUI();redrawAll()};
 al.append(acc,rs);w.append(al);return w}
function kbTab(){const w=mk('div');
 w.append(mk('div','sub','Comportament'),uc('Proiectează automat la căutarea referinței','check','autoProject'),
  uc('Săgețile proiectează','select','navMode',[['ifVisible','Doar dacă e ceva pe ecran'],['live','Mereu'],['never','Niciodată (doar selectează)']]),
  uc('Click pe verset îl proiectează','check','clickProject'),uc('Tastarea merge direct în căutare','check','autoFocus'),mk('div','sub','Scurtături de taste'));
 w.append(mk('p','hint',kbNote||'Click pe o scurtătură, apoi apasă combinația dorită. Esc anulează; ↺ readuce valoarea implicită.'));
 ACT.forEach(([a,name])=>{const r=mk('div','kbrow'),b=mk('button','kbd',pretty(UI.kb[a])),rs=mk('button','mini','↺');
  b.onclick=()=>{capA=a;b.textContent='Apasă tastele…';b.classList.add('cap')};
  rs.onclick=()=>{UI.kb[a]=DEF_UI.kb[a];kbNote='';updateHint();saveUI();redrawAll()};r.append(mk('span','',name),b,rs);w.append(r)});
 return w}
function renum(){const L=UI.layout;[0,1,2,3].forEach(c=>{PANELS.map(p=>p[0]).filter(id=>L.p[id].col===c).sort((a,b)=>L.p[a].o-L.p[b].o).forEach((id,i)=>{L.p[id].o=i*10})})}
function shiftP(id,d){const L=UI.layout,ids=PANELS.map(p=>p[0]).filter(x=>L.p[x].col===L.p[id].col).sort((a,b)=>L.p[a].o-L.p[b].o),i=ids.indexOf(id),j=i+d;if(j<0||j>=ids.length)return;
 const t=L.p[id].o;L.p[id].o=L.p[ids[j]].o;L.p[ids[j]].o=t;renum();applyLayout();saveUI();redrawAll()}
function layoutTab(){const w=mk('div'),L=UI.layout,G=groupsOf(),fx=G[1].length?1:G.findIndex(g=>g.length);
 w.append(mk('p','hint','Mută, redimensionează sau ascunde fiecare panou. Înălțime 0 = automat. „½” = stă pe jumătate de lățime lângă panoul următor. O coloană fără panouri dispare.'),mk('div','sub','Lățimea coloanelor'));
 [0,1,2,3].forEach(i=>{const l=mk('label','scard'),wr=mk('div','rng-wrap'),e=mk('input'),sp=mk('span'),pv=mk('span','val-pill'),fl=i===fx,
  lt=()=>{sp.textContent='Coloana '+(i+1)+(fl?' (flexibilă)':'');pv.textContent=fl?'auto':L.cols[i]+' px'};
  lt();l.append(sp);e.type='range';e.min=120;e.max=700;e.step=10;e.value=L.cols[i]||300;e.disabled=fl;
  e.oninput=()=>{L.cols[i]=+e.value;lt();applyLayout();saveUI()};wr.append(e,pv);l.append(wr);w.append(l)});
 w.append(mk('div','sub','Panouri'));
 PANELS.forEach(([id,name])=>{const P=L.p[id],r=mk('div','lrow'),v=mk('input','sw'),sc=mk('select'),up=mk('button','mini','▲'),dn=mk('button','mini','▼'),hf=mk('input'),hh=mk('input'),hv=mk('span','',P.h||'auto');
  v.type='checkbox';v.checked=!!P.vis;v.onchange=()=>{P.vis=v.checked?1:0;applyLayout();saveUI();redrawAll()};
  [0,1,2,3].forEach(i=>{const o=mk('option','','Col. '+(i+1));o.value=i;sc.append(o)});sc.value=P.col;sc.onchange=()=>{P.col=+sc.value;P.o=999;renum();applyLayout();saveUI();redrawAll()};
  up.onclick=()=>shiftP(id,-1);dn.onclick=()=>shiftP(id,1);
  hf.type='checkbox';hf.checked=!!P.half;hf.title='Jumătate de lățime';hf.onchange=()=>{P.half=hf.checked?1:0;applyLayout();saveUI()};
  hh.type='range';hh.min=0;hh.max=900;hh.step=10;hh.value=P.h;hh.oninput=()=>{P.h=+hh.value;hv.textContent=P.h||'auto';applyLayout();saveUI()};
  r.append(v,mk('b','',name),sc,up,dn,hf,hh,hv);w.append(r)});
 const rb=mk('button','','↺ Resetează aranjamentul');rb.style.marginTop='10px';rb.onclick=()=>{UI.layout=mergeUI({}).layout;applyAll();saveUI();redrawAll()};w.append(rb);return w}
addEventListener('keydown',e=>{if(!capA)return;e.preventDefault();e.stopImmediatePropagation();const c=combo(e);if(!c)return;
 if(c==='Escape'){capA=null;redrawAll();return}
 const dup=Object.keys(UI.kb).find(a=>a!==capA&&UI.kb[a]===c),nm=Object.fromEntries(ACT);
 if(dup)UI.kb[dup]='';UI.kb[capA]=c;kbNote=dup?'Atenție: '+pretty(c)+' era folosită la „'+nm[dup]+'” – acea scurtătură a fost dezactivată.':'';
 capA=null;updateHint();saveUI();redrawAll()},true);
/* ====== Scriptora: Biblie (import / schimbare / eliminare), bun venit, fundal pe moduri ====== */
let LIB=null,welcomeOn=false,bibleMsg=null,STS={};
const fmtN=n=>Number(n||0).toLocaleString('ro-RO');
const fmtDate=s=>{try{return new Date(s).toLocaleString('ro-RO',{dateStyle:'medium',timeStyle:'short'})}catch(e){return s||'—'}};
const postJson=(u,o)=>api(u,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(o||{})});
const pfx=(o,P)=>Object.fromEntries(Object.entries(o).map(([k,v])=>[P+k,v]));
function fillMediaSel(s){s.innerHTML='<option value="">—</option>'+mediaFiles.map(x=>'<option>'+x.replace(/[<&]/g,'')+'</option>').join('')}
function applyVals(root){root.querySelectorAll('[data-s]').forEach(el=>{const v=STS[el.dataset.s];if(v===undefined)return;if(el.type==='checkbox')el.checked=!!v;else el.value=v;
  if(el.type==='range'&&el.nextElementSibling&&el.nextElementSibling.classList.contains('val-pill'))el.nextElementSibling.textContent=fmtUnit(el.dataset.s,v)})}
function dlg({title,body,choices,buttons}){return new Promise(res=>{
 const o=mk('div','dlgo'),d=mk('div','dlg'),row=mk('div','drow'),btns=[];let sel=null;
 const close=v=>{o.classList.add('out');setTimeout(()=>o.remove(),200);res({value:v,choice:sel})};
 d.append(mk('h3','',title));if(body)d.append(mk('p','',body));
 if(choices){const l=mk('div','dchoices');choices.forEach(c=>{const r=mk('div','dch');r.append(mk('b','',c.label),mk('span','',c.sub||''));
  r.onclick=()=>{sel=c.value;[...l.children].forEach(x=>x.classList.toggle('on',x===r));btns.forEach(b=>{if(b.needs)b.el.disabled=false})};l.append(r)});d.append(l)}
 buttons.forEach(b=>{const e=mk('button',b.primary?'go':b.danger?'stop':'',b.label);if(choices&&b.needs)e.disabled=true;e.onclick=()=>close(b.value);btns.push({el:e,needs:b.needs,primary:b.primary});row.append(e)});
 d.append(row);o.append(d);o.onclick=e=>{if(e.target===o)close(null)};document.body.append(o);
 setTimeout(()=>{const p=btns.find(x=>x.primary&&!x.el.disabled);if(p)p.el.focus()},60)})}
async function bibleStage(file){const fd=new FormData();fd.append('file',file,file.name);let j;
 try{j=await(await fetch('/api/bible/stage',{method:'POST',body:fd})).json()}catch(e){throw new Error('Nu am putut trimite fișierul către aplicație.')}
 if(!j.ok)throw new Error(j.error||'Importul a eșuat.');return j}
async function bibleCommit(token,activate){const j=await postJson('/api/bible/commit',{token,activate});if(!j.ok)throw new Error(j.error||'Importul a eșuat.');return j}
async function refreshLib(){try{LIB=await api('/api/bible/library')}catch(e){LIB=null;return}redrawAll()}
function setMsg(m,t){bibleMsg=m?{m,t:t||'info'}:null;redrawAll()}
async function reloadBible(){books=await api('/api/books');bk=null;cur=null;items=[];idx=-1;mode='chapter';renderBooks();renderList();
 const i=await api('/api/info');$('#verName').textContent=i.hasBible?i.name:'—';
 if(books.length){bk=books[0];await loadChapter(bk.code,bk.chs[0],1,false)}else{$('#vh').textContent='Versete';$('#nch').value=1;$('#nv').value=1}
 say(i.hasBible?'Biblie: '+i.name+' · '+fmtN(i.verses)+' versete':'Nicio Biblie instalată')}
function showWelcome(on){const w=$('#welcome');welcomeOn=on;
 if(on){$('#werr').style.display='none';setWBusy(false);w.classList.remove('out');w.classList.add('show')}else{w.classList.add('out');setTimeout(()=>w.classList.remove('show','out'),350)}}
function setWBusy(b){$('#wbusy').style.display=b?'flex':'none';$('#wimp').disabled=b}
async function welcomeImport(file){if(!file)return;$('#werr').style.display='none';setWBusy(true);
 try{const s=await bibleStage(file);await bibleCommit(s.token,true);await reloadBible();showWelcome(false);await refreshLib();say('Biblia «'+s.info.name+'» a fost importată.')}
 catch(e){const b=$('#werr');b.textContent=e.message;b.style.display='block';$('#wfile').value=''}finally{setWBusy(false)}}
function openBibleSettings(){tabI=0;drawer(true)}
async function doImport(file){if(!file)return;setMsg('Se validează «'+file.name+'»…','info');
 try{const s=await bibleStage(file),i=s.info,sum='«'+i.name+'» · '+i.books+' cărți · '+fmtN(i.verses)+' versete';
  if(!LIB||!LIB.hasBible){await bibleCommit(s.token,true);await reloadBible();setMsg('Biblia '+sum+' a fost importată și activată.','ok')}
  else{const r=await dlg({title:'Biblie validă',body:sum+'. Dorești să o activezi acum? Biblia curentă rămâne instalată și o poți reactiva oricând.',
    buttons:[{label:'Activează',value:'act',primary:true},{label:'Doar salvează',value:'save'},{label:'Anulează',value:null}]});
   if(r.value===null){await postJson('/api/bible/cancel',{token:s.token});setMsg('Import anulat. Biblia activă nu a fost modificată.','info')}
   else{await bibleCommit(s.token,r.value==='act');if(r.value==='act')await reloadBible();setMsg(r.value==='act'?'Biblia '+sum+' este acum activă.':'Biblia '+sum+' a fost salvată în bibliotecă.','ok')}}
 }catch(e){setMsg(e.message,'err')}finally{await refreshLib()}}
async function activateId(id){try{const j=await postJson('/api/bible/activate',{id});if(!j.ok)throw new Error(j.error);await reloadBible();setMsg('Biblia activă a fost schimbată.','ok')}catch(e){setMsg(e.message,'err')}finally{await refreshLib()}}
async function doSwitch(){const others=(LIB.bibles||[]).filter(b=>!b.active);
 if(!others.length){setMsg('Nu ai alte Biblii instalate. Folosește „Importă Biblia” pentru a adăuga una.','info');return}
 const r=await dlg({title:'Schimbă Biblia',body:'Alege Biblia pe care vrei s-o folosești.',choices:others.map(b=>({label:b.name,sub:b.books+' cărți · '+fmtN(b.verses)+' versete',value:b.id})),
  buttons:[{label:'Activează',value:'ok',primary:true,needs:true},{label:'Anulează',value:null}]});
 if(r.value==='ok'&&r.choice)await activateId(r.choice)}
async function doRemove(){const c=(LIB.bibles||[]).find(b=>b.active);if(!c)return;const last=LIB.bibles.length===1;
 const r=await dlg({title:'Elimină Biblia',body:'Biblia «'+c.name+'» va fi ștearsă de pe acest calculator.'+(last?' Este singura Biblie instalată: aplicația va reveni la ecranul de import.':' Va fi activată automat următoarea Biblie instalată.'),
  buttons:[{label:'Elimină',value:'ok',danger:true},{label:'Anulează',value:null}]});
 if(r.value!=='ok')return;
 try{const j=await postJson('/api/bible/remove',{id:c.id});if(!j.ok)throw new Error(j.error);await reloadBible();await refreshLib();
  if(!j.hasBible){drawer(false);showWelcome(true)}else setMsg('Biblia a fost eliminată.','ok')}catch(e){setMsg(e.message,'err')}}
function bibleTab(){const w=mk('div');
 if(LIB===null){w.append(mk('p','hint','Se încarcă informațiile despre Biblie…'));refreshLib();return w}
 const act=LIB.bibles.find(b=>b.active),cur=act||(LIB.locked&&LIB.hasBible?{name:LIB.loaded.name,original:LIB.loaded.file,format:'setată prin BIBLE_FILE',books:LIB.loaded.books,verses:LIB.loaded.verses}:null);
 w.append(mk('div','sub','Biblia instalată'));const card=mk('div','bcard');
 if(cur){card.append(mk('h4','',cur.name));const g=mk('div','bgrid');
  [['Fișier original',cur.original||'—'],['Format',cur.format||'—'],['Cărți',cur.books],['Capitole',cur.chapters!=null?fmtN(cur.chapters):'—'],['Versete',fmtN(cur.verses)],['Importată',cur.imported?fmtDate(cur.imported):'—']]
   .forEach(([a,b])=>g.append(mk('span','k',a),mk('span','v',String(b))));card.append(g)}
 else card.append(mk('h4','','Nicio Biblie instalată'),mk('p','hint','Importă o Biblie în format Zefania XML pentru a putea folosi Scriptora.'));
 w.append(card);
 const row=mk('div','brow'),fi=mk('input'),bi=mk('button','go','Importă Biblia'),bs=mk('button','','Schimbă Biblia'),br=mk('button','stop','Elimină Biblia');
 fi.type='file';fi.accept='.xml,application/xml,text/xml';fi.hidden=true;fi.onchange=()=>{const f=fi.files[0];fi.value='';doImport(f)};
 bi.onclick=()=>fi.click();bs.onclick=doSwitch;br.onclick=doRemove;br.disabled=!act;if(LIB.locked)[bi,bs,br].forEach(b=>{b.disabled=true});
 row.append(bi,bs,br,fi);w.append(row);
 if(LIB.locked)w.append(mk('div','bmsg info','Biblia este fixată prin variabila de mediu BIBLE_FILE (mod dezvoltare); gestionarea din aplicație este dezactivată.'));
 if(bibleMsg)w.append(mk('div','bmsg '+bibleMsg.t,bibleMsg.m));
 if(LIB.bibles.length>1){w.append(mk('div','sub','Biblii instalate'));
  LIB.bibles.forEach(b=>{const r=mk('div','binst'+(b.active?' on':'')),t=mk('div','bit');t.append(mk('div','bi1',b.name),mk('div','bi2',b.books+' cărți · '+fmtN(b.verses)+' versete · '+b.format));r.append(t);
   if(b.active)r.append(mk('span','badge','Activă'));else{const a=mk('button','mini','Activează');a.onclick=()=>activateId(b.id);if(LIB.locked)a.disabled=true;r.append(a)}w.append(r)})}
 w.append(mk('p','hint','Format acceptat: Zefania XML (.xml), cu toate cele 66 de cărți. Biblia se păstrează în: '+LIB.dir));
 return w}
const BGKEYS=[['bgType','Tip fundal','select',[['solid','Culoare'],['gradient','Gradient'],['animated','Animat'],['media','Imagine/video/GIF']]],
 ['anim','Animație','select',[['aurora','Aurora'],['shift','Gradient viu'],['stars','Stele'],['bokeh','Bokeh']]],['animSpeed','Viteză animație','range',[0.2,3,0.1]],
 ['color1','Culoare 1','color'],['color2','Culoare 2','color'],['color3','Culoare accent','color'],['angle','Unghi gradient','range',[0,360,5]],
 ['media','Fișier media','media'],['media','Încarcă fișier','upload'],['overlay','Întunecare (overlay)','range',[0,0.9,0.05]]];
function sctl(P,it){const[k,l,t,o]=it,key=P+k,lab=ctl([key,l,t,o]),e=lab.querySelector('[data-s]');
 if(e)e.addEventListener('input',()=>post({settings:{[key]:e.type==='checkbox'?e.checked:e.type==='range'?Number(e.value):e.value}}));return lab}
function bgTgtSync(){const idle=UI.bgTarget==='idle';$('#tgMain').classList.toggle('on',!idle);$('#tgIdle').classList.toggle('on',idle);renderThemes(STS)}
function bgTab(){const w=mk('div'),idle=UI.bgTarget==='idle',P=idle?'i':'',seg=mk('div','seg bgseg');
 [['main','Când se afișează un verset'],['idle','Când nu e afișat nimic']].forEach(([v,l])=>{const b=mk('button',(idle?v==='idle':v==='main')?'on':'',l);
  b.onclick=()=>{UI.bgTarget=v;saveUI();redrawAll();bgTgtSync()};seg.append(b)});
 w.append(seg,mk('p','hint',idle?'Fundalul de aici apare când nu e afișat niciun verset (după Esc / Ascunde), împreună cu ceasul și widgeturile.'
  :'Fundalul de aici apare cât timp un verset e pe ecran. Îl poți schimba oricând, chiar în timpul afișării – se aplică imediat.'));
 if(idle)w.append(sctl('',['idleBg','Folosește un fundal separat când nu e nimic afișat','check']));
 const body=mk('div','bgbody');if(idle&&!STS.idleBg)body.style.opacity='.5';
 const g=mk('div','gal');PRE.forEach(p=>{const d=mk('div','pre',p.n),s=p.s;d.style.background=`linear-gradient(160deg,${s.color1},${s.color2})`;if(s.bgType==='animated')d.append(mk('i','','✦'));
  d.onclick=()=>{post({settings:{...(idle?{idleBg:true}:{}),...pfx({angle:160,...s},P)}});q.focus()};g.append(d)});body.append(g);
 BGKEYS.forEach(it=>body.append(sctl(P,it)));w.append(body);w.querySelectorAll('.mediaSel').forEach(fillMediaSel);applyVals(w);return w}
{const FT=TABS.find(t=>t.t==='Fundal');FT.pre=null;FT.items=[];FT.custom=()=>reg(bgTab);
 const WT=TABS.find(t=>t.t==='Widgeturi');WT.items.unshift(['idleLogo','Logo Scriptora pe ecranul idle','check'])}
TABS.unshift({t:'Biblie',ico:'📖',custom:()=>reg(bibleTab)});
TABS.push({t:'Teme',ico:'🎨',custom:()=>reg(themeTab)},{t:'Aspect',ico:'✨',custom:()=>reg(aspectTab)},{t:'Taste',ico:'⌨',custom:()=>reg(kbTab)},{t:'Aranjare',ico:'📐',custom:()=>reg(layoutTab)});
applyAll();
TABS.forEach((T,i)=>{const b=mk('button','tab');b.append(mk('span','ico',T.ico),mk('span','',T.t),mk('span','num',String(i+1)));b.onclick=()=>openTab(i);$('#tabs').append(b);
 const p=mk('div','pane');p.dataset.title=T.t;if(T.pre)p.append(gallery());(T.items||[]).forEach(it=>p.append(ctl(it)));if(T.custom)p.append(T.custom());
 (T.post||[]).forEach(k=>{if(k==='transitions')p.append(transitionsBox());if(k==='screens')p.append(screens())});$('#panes').append(p)});
$('#bSet').onclick=()=>drawer(!document.body.classList.contains('open'));$('#dx').onclick=$('#shade').onclick=()=>drawer(false);
document.querySelectorAll('[data-s]').forEach(el=>{el.addEventListener('input',()=>post({settings:{[el.dataset.s]:
 el.type==='checkbox'?el.checked:el.type==='range'?Number(el.value):el.value}}))});
function now(){$('#dot').classList.toggle('on',!!last.visible);$('#liveTxt').textContent=last.visible?last.label+' — '+last.text:'Ascuns'}
function project(label,text){if(frozen){say('❄ Înghețat – apasă Freeze pentru a continua');return false}
 last={visible:true,label,text};post(last);now();hist=[{label,text},...hist.filter(h=>h.label!==label)].slice(0,40);ls.set('hist',hist);renderHist();return true}
function hl(el,text,spans){if(!spans||!spans.length){el.textContent=text;return}let p=0;spans.forEach(([a,b])=>{if(a<p)return;el.append(text.slice(p,a),mk('mark','',text.slice(a,b)));p=b});el.append(text.slice(p))}
const lab=it=>mode==='chapter'?cur.bookName+' '+cur.chapter+':'+it.v:it.bookName+' '+it.chapter+':'+it.verse;
function renderBooks(){const f=norm($('#bf').value),box=$('#books');box.textContent='';let sec=-1;
 books.forEach(b=>{if(f&&!norm(b.name).includes(f))return;const s=b.i<39?0:1;
  if(s!==sec){sec=s;box.append(mk('div','sec',s?'Noul Testament':'Vechiul Testament'))}
  const d=mk('div','bk'+(bk&&bk.code===b.code?' on':''),b.name);d.onclick=()=>{bk=b;loadChapter(b.code,b.chs[0],1,false);q.focus()};box.append(d)})}
function renderList(){const l=$('#list');l.textContent='';$('#vh').textContent=mode==='chapter'?(cur?cur.bookName+' '+cur.chapter:'Versete'):'Rezultate ('+items.length+')';
 items.forEach((it,i)=>{const d=mk('div','card'+(i===idx?' on':'')),n=mk('div','cn'),cb=mk('div','cb'),b1=mk('button','pl','▶'),b2=mk('button','','+'),t=mk('div','ct');
  cb.append(b1,b2);n.append(mk('div','cl',mode==='chapter'?cur.chapter+' : '+it.v:it.bookName+' '+it.chapter+':'+it.verse),cb);hl(t,it.text,it.spans);
  b1.onclick=e=>{e.stopPropagation();idx=i;select()};b2.onclick=e=>{e.stopPropagation();addProg(it)};
  d.onclick=()=>{if(mode==='chapter'){idx=i;select()}else loadChapter(it.book,it.chapter,it.verse,true)};d.append(n,t);l.append(d)})}
function select(){const it=items[idx];if(!it)return;project(lab(it),it.text);
 [...$('#list').children].forEach((c,i)=>c.classList.toggle('on',i===idx));$('#list').children[idx]?.scrollIntoView({block:'nearest'})}
function setChapter(r,show){mode='chapter';cur=r;items=r.verses.map(([v,text])=>({v,text}));idx=show?items.findIndex(i=>i.v===r.verse):-1;
 bk=books.find(b=>b.code===r.book)||bk;$('#nch').value=r.chapter;$('#nv').value=r.verse;renderBooks();renderList();if(show)select();say(r.bookName+' '+r.chapter+' · '+items.length+' versete')}
async function loadChapter(book,ch,v,show){const r=await api(`/api/chapter?book=${book}&chapter=${ch}&verse=${v}`);if(r.type==='ref')setChapter(r,show);else say(r.msg)}
function showResults(r){mode='search';items=r;idx=-1;renderList();say(r.length+' rezultate – ↑/↓ sau click')}
async function submit(){const v=q.value.trim();if(!v)return;const r=await api('/api/lookup?q='+encodeURIComponent(v));
 if(r.type==='ref'){setChapter(r,true);q.select()}else if(r.type==='search'){showResults(r.results);q.select()}else say(r.msg)}
async function doSearch(){const v=$('#sq').value.trim();if(!v)return;const rg=$('#sr').value==='book'&&bk?bk.code:$('#sr').value;
 const r=await api('/api/search?'+new URLSearchParams({q:v,range:rg,accent:+$('#sa').checked,whole:+$('#sw').checked,wild:+$('#sx').checked}));
 if(r.length)showResults(r);else say('Nicio potrivire pentru „'+v+'”')}
function view(){if(bk)loadChapter(bk.code,+$('#nch').value||1,+$('#nv').value||1,true)}
function move(d){if(!items.length)return;const ni=idx+d;
 if(ni>=0&&ni<items.length){idx=ni;select()}else if(mode==='chapter')chap(d)}
function chap(d){if(!cur||!bk)return;const n=cur.chapter+d;if(n>=bk.chs[0]&&n<=bk.chs[bk.chs.length-1])loadChapter(cur.book,n,d>0?1:-1,true)}
function hide(){last.visible=false;post({visible:false});now()}
function resync(){post(last);say('Resincronizat cu /live')}
function renderHist(){const l=$('#hist');l.textContent='';hist.forEach(h=>{const d=mk('div','pi',h.label);d.title=h.text;d.onclick=()=>project(h.label,h.text);l.append(d)})}
function saveProg(){ls.set('prog',prog);renderProg()}
function addProg(it){if(!it)return;prog.push({label:lab(it),text:it.text});saveProg();say('Adăugat în program: '+lab(it))}
function renderProg(){const l=$('#prog');l.textContent='';prog.forEach((p,i)=>{const d=mk('div','pi'+(i===ap.i?' on':'')),x=mk('button','mini','✕');
 x.onclick=e=>{e.stopPropagation();prog.splice(i,1);saveProg()};d.append(mk('span','',p.label),x);d.onclick=()=>project(p.label,p.text);l.append(d)})}
function apStop(){clearTimeout(ap.t);ap.t=null;ap.i=-1;$('#apPlay').textContent='▶ Play';renderProg()}
function apStep(){if(!prog.length)return apStop();ap.k++;
 if(ap.k>=ap.order.length){if(!$('#apLoop').checked)return apStop();ap.k=0}
 ap.i=ap.order[ap.k];renderProg();const p=prog[ap.i];project(p.label,p.text);ap.t=setTimeout(apStep,Math.max(1,+$('#apDur').value||8)*1000)}
function apStart(){if(!prog.length){say('Programul e gol – adaugă versete cu +');return}ap.order=[...prog.keys()];
 if($('#apShuf').checked)for(let i=ap.order.length-1;i>0;i--){const j=Math.floor(Math.random()*(i+1));[ap.order[i],ap.order[j]]=[ap.order[j],ap.order[i]]}
 ap.k=-1;$('#apPlay').textContent='■ Stop';apStep()}
function renderThemes(s){const g=$('#themes');g.textContent='';
 PRE.forEach(p=>{const d=mk('div','tt'),x=p.s;d.style.background=`linear-gradient(160deg,${x.color1},${x.color2})`;d.append(mk('b','',p.n));
  if(x.bgType==='animated')d.append(mk('i','','✦'));d.onclick=()=>{post({settings:{angle:160,...x}});q.focus()};g.append(d)});
 mediaFiles.forEach(f=>{const v=/\.(mp4|webm|ogv|mkv|mov)$/i.test(f),d=mk('div','tt'+(s.bgType==='media'&&s.media===f?' sel':''));d.title=f;
  d.style.background=v?'#16213a':`#000 center/cover url("/media/${encodeURIComponent(f)}")`;if(v)d.append(mk('b','','▶ '+f));
  d.onclick=()=>{post({settings:{bgType:'media',media:f}});q.focus()};g.append(d)})}
$('#bShow').onclick=()=>{idx>=0?select():submit()};$('#bHide').onclick=hide;$('#bPrev').onclick=()=>move(-1);$('#bNext').onclick=()=>move(1);
$('#bFreeze').onclick=e=>{frozen=!frozen;e.target.classList.toggle('on-btn',frozen);e.target.textContent=frozen?'❄ Înghețat':'❄ Freeze'};
$('#bLive').onclick=()=>window.open('/live','bsLive','width=1280,height=720');$('#bMore').onclick=()=>drawer(true);
$('#sClock').onclick=()=>post({settings:{idleMode:'clock'}});$('#sBlack').onclick=()=>post({settings:{idleMode:'black'}});
$('#bf').oninput=renderBooks;$('#bView').onclick=view;$('#bSearch').onclick=doSearch;$('#cPrev').onclick=()=>chap(-1);$('#cNext').onclick=()=>chap(1);
$('#apPlay').onclick=()=>ap.t?apStop():apStart();
$('#pAdd').onclick=()=>addProg(items[idx]);$('#pNew').onclick=()=>{prog=[];saveProg()};
$('#pSave').onclick=()=>{const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([JSON.stringify(prog,null,1)],{type:'application/json'}));a.download='program.json';a.click()};
$('#pLoad').onclick=()=>$('#pFile').click();
$('#pFile').onchange=async e=>{try{const d=JSON.parse(await e.target.files[0].text());if(Array.isArray(d)){prog=d.filter(x=>x&&x.label&&x.text);saveProg()}}catch(err){say('Fișier de program invalid')}};
const pv=$('#pv'),ifr=pv.querySelector('iframe');let asp='16/9';
function fitPv(){const[x,y]=asp.split('/').map(Number);pv.style.aspectRatio=x+'/'+y;ifr.style.height=(1280*y/x)+'px';ifr.style.transform='scale('+pv.clientWidth/1280+')'}
new ResizeObserver(fitPv).observe(pv);
async function loadMedia(){mediaFiles=await api('/api/media');tk='';document.querySelectorAll('.mediaSel').forEach(s=>{s.innerHTML='<option value="">—</option>'+mediaFiles.map(x=>'<option>'+x.replace(/[<&]/g,'')+'</option>').join('')})}
function marks(){if(mode==='chapter'&&!cur)return;[...$('#list').children].forEach((c,i)=>{const it=items[i];
 c.classList.toggle('sel',i===idx);c.classList.toggle('on',!!(it&&last.visible&&lab(it)===last.label))})}
function scrollSel(){$('#list').children[idx]?.scrollIntoView({block:'nearest'})}
function now(){$('#dot').classList.toggle('on',!!last.visible);$('#liveTxt').textContent=last.visible?last.label+' — '+last.text:'Ascuns';marks()}
function showSel(){const it=items[idx];if(!it){say('Nimic selectat – caută mai întâi o referință');return}project(lab(it),it.text);marks();scrollSel()}
function select(){showSel()}
const navProj=()=>UI.navMode==='live'||(UI.navMode==='ifVisible'&&last.visible);
function renderList(){const l=$('#list');l.textContent='';$('#vh').textContent=mode==='chapter'?(cur?cur.bookName+' '+cur.chapter:'Versete'):'Rezultate ('+items.length+')';
 items.forEach((it,i)=>{const d=mk('div','card'),n=mk('div','cn'),cb=mk('div','cb'),b1=mk('button','pl','▶'),b2=mk('button','','+'),t=mk('div','ct');
  const go=proj=>{if(mode==='chapter'){idx=i;proj?showSel():marks()}else loadChapter(it.book,it.chapter,it.verse,true,proj)};
  cb.append(b1,b2);n.append(mk('div','cl',mode==='chapter'?cur.chapter+' : '+it.v:it.bookName+' '+it.chapter+':'+it.verse),cb);hl(t,it.text,it.spans);
  b1.onclick=e=>{e.stopPropagation();go(true)};b2.onclick=e=>{e.stopPropagation();addProg(it)};
  d.onclick=()=>go(UI.clickProject);d.ondblclick=()=>go(true);d.append(n,t);l.append(d)});marks()}
function setChapter(r,sel,proj){mode='chapter';cur=r;items=r.verses.map(([v,text])=>({v,text}));idx=sel?Math.max(0,items.findIndex(i=>i.v===r.verse)):-1;
 bk=books.find(b=>b.code===r.book)||bk;$('#nch').value=r.chapter;$('#nv').value=r.verse;renderBooks();renderList();
 if(sel){scrollSel();if(proj)showSel()}say(r.bookName+' '+r.chapter+' · '+items.length+' versete')}
async function loadChapter(book,ch,v,sel,proj){const r=await api(`/api/chapter?book=${book}&chapter=${ch}&verse=${v}`);if(r.type==='ref')setChapter(r,sel,proj);else say(r.msg)}
function showResults(r){mode='search';items=r;idx=-1;renderList();say(r.length+' rezultate – ↑/↓ sau click')}
async function submit(){const v=q.value.trim();if(!v)return;const r=await api('/api/lookup?q='+encodeURIComponent(v));
 if(r.type==='ref'){setChapter(r,true,UI.autoProject);q.select();
  if(!UI.autoProject)say('Găsit: '+r.bookName+' '+r.chapter+':'+r.verse+' – apasă „Afișează” / '+pretty(UI.kb.show)+' pentru a proiecta')}
 else if(r.type==='search'){showResults(r.results);q.select()}else say(r.msg)}
function view(){if(bk)loadChapter(bk.code,+$('#nch').value||1,+$('#nv').value||1,true,true)}
function move(d){if(!items.length)return;const ni=idx+d;
 if(ni>=0&&ni<items.length){idx=ni;if(navProj())showSel();else{marks();scrollSel()}}else if(mode==='chapter')chap(d)}
function chap(d){if(!cur||!bk)return;const n=cur.chapter+d;if(n>=bk.chs[0]&&n<=bk.chs[bk.chs.length-1])loadChapter(cur.book,n,d>0?1:-1,true,navProj())}
function toggleFreeze(){frozen=!frozen;const b=$('#bFreeze');b.classList.toggle('on-btn',frozen);b.textContent=frozen?'❄ Înghețat':'❄ Freeze';say(frozen?'Înghețat – proiecția nu se schimbă':'Freeze oprit')}
const ACTIONS={focusSearch:()=>{q.focus();q.select()},show:showSel,hide:()=>{hide();apStop()},prev:()=>move(-1),next:()=>move(1),prevChap:()=>chap(-1),nextChap:()=>chap(1),
 freeze:toggleFreeze,resync:resync,settings:()=>drawer(true)};
addEventListener('keydown',e=>{if(welcomeOn)return;const c=combo(e);if(!c)return;const open=document.body.classList.contains('open'),act=Object.keys(UI.kb).find(a=>UI.kb[a]&&UI.kb[a]===c);
 if(open){if(c==='Escape'||act==='settings'){e.preventDefault();drawer(false);return}
  if(!e.target.matches('input,select,textarea')&&/^[0-9]$/.test(e.key)){const n=(+e.key+9)%10;if(n<TABS.length){e.preventDefault();openTab(n)}}return}
 const t=e.target,inp=t.matches('input,select,textarea'),mod=e.ctrlKey||e.altKey||e.metaKey,prt=e.key.length===1&&!mod;
 if(e.key==='Enter'&&!mod){if(t.id==='sq'){e.preventDefault();doSearch();return}if(t.id==='nch'||t.id==='nv'){e.preventDefault();view();return}}
 if(!act){if(UI.autoFocus&&!inp&&prt)q.focus();return}
 if(inp&&t!==q&&!mod&&e.key!=='Escape'&&!/^F\d+$/.test(e.key))return;
 if(t===q&&prt)return;
 if(act==='search'){if(t===q){e.preventDefault();submit()}return}
 e.preventDefault();ACTIONS[act]&&ACTIONS[act]()});
$('#bShow').onclick=showSel;$('#bFreeze').onclick=toggleFreeze;$('#bView').onclick=view;
function sync(st){last={visible:st.visible,label:st.label,text:st.text};now();const s=st.settings,flip=!!s.idleBg!==!!STS.idleBg;STS=s;
 $('#sClock').classList.toggle('on',s.idleMode==='clock');$('#sBlack').classList.toggle('on',s.idleMode==='black');
 if(s.aspect!==asp){asp=s.aspect;fitPv()}
 const k=s.bgType+s.media+s.ibgType+s.imedia+UI.bgTarget+mediaFiles.join();if(k!==tk){tk=k;renderThemes(s)}
 if(!uiTimer){const inc=mergeUI(s.ui);if(JSON.stringify(inc)!==JSON.stringify(UI)){UI=inc;applyAll();redrawAll()}}
 document.querySelectorAll('.tr-card').forEach(c=>c.classList.toggle('sel',c.dataset.tr===(s.transition||'fade')));
 document.querySelectorAll('[data-s]').forEach(el=>{if(el===document.activeElement)return;const v=s[el.dataset.s];
  if(el.type==='checkbox')el.checked=!!v;else el.value=v;
  if(el.type==='range'&&el.nextElementSibling?.classList.contains('val-pill'))el.nextElementSibling.textContent=fmtUnit(el.dataset.s,v)});if(flip)redrawAll()}
/* ---- Scriptora: fundal pe moduri în panoul „Teme și fundaluri” + ecran de bun venit ---- */
function renderThemes(s){const g=$('#themes'),idle=UI.bgTarget==='idle',P=idle?'i':'',pick=k=>s[P+k],on=idle?{idleBg:true}:{};g.textContent='';
 PRE.forEach(p=>{const d=mk('div','tt'),x=p.s;d.style.background=`linear-gradient(160deg,${x.color1},${x.color2})`;d.append(mk('b','',p.n));
  if(x.bgType==='animated')d.append(mk('i','','✦'));d.onclick=()=>{post({settings:{...on,...pfx({angle:160,...x},P)}});q.focus()};g.append(d)});
 mediaFiles.forEach(f=>{const v=/\.(mp4|webm|ogv|mkv|mov)$/i.test(f),d=mk('div','tt'+(pick('bgType')==='media'&&pick('media')===f?' sel':''));d.title=f;
  d.style.background=v?'#16213a':`#000 center/cover url("/media/${encodeURIComponent(f)}")`;if(v)d.append(mk('b','','▶ '+f));
  d.onclick=()=>{post({settings:{...on,...pfx({bgType:'media',media:f},P)}});q.focus()};g.append(d)})}
$('#tgMain').onclick=()=>{UI.bgTarget='main';saveUI();redrawAll();bgTgtSync()};
$('#tgIdle').onclick=()=>{UI.bgTarget='idle';saveUI();redrawAll();bgTgtSync()};
$('#wimp').onclick=()=>$('#wfile').click();$('#wfile').onchange=e=>{const f=e.target.files[0];e.target.value='';welcomeImport(f)};
{const c=$('#wcard');['dragenter','dragover'].forEach(n=>c.addEventListener(n,e=>{e.preventDefault();c.classList.add('drag')}));
 ['dragleave','drop'].forEach(n=>c.addEventListener(n,e=>{e.preventDefault();c.classList.remove('drag')}));
 c.addEventListener('drop',e=>{const f=e.dataTransfer.files[0];if(f)welcomeImport(f)})}
(async()=>{books=await api('/api/books');renderBooks();await loadMedia();{const st0=await api('/api/state');UI=mergeUI(st0.settings.ui);applyAll();redrawAll();sync(st0)}renderProg();renderHist();
 const i=await api('/api/info');$('#verName').textContent=i.hasBible?i.name:'—';say(i.hasBible?'Biblie: '+i.name+' · '+i.verses+' versete':'Nicio Biblie instalată');showWelcome(!i.hasBible);
 if(books.length){bk=books[0];loadChapter(bk.code,bk.chs[0],1,false)}q.focus();
 const qs=new URLSearchParams(location.search);if(qs.get('live')==='1'){const g=k=>qs.get(k);
  window.open('/live','bsLive',g('x')!==null?`left=${g('x')},top=${g('y')||0},width=${g('w')||1280},height=${g('h')||720}`:'width=1280,height=720')}
 new EventSource('/api/events').onmessage=e=>sync(JSON.parse(e.data))})();
</script></html>"""

# ---------------------------------------------------------------- UI proiecție
LIVE_HTML = r"""<!doctype html><html lang="ro"><meta charset="utf-8"><title>Scriptora – Live</title><link rel="icon" href="/icon.png">
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>
html,body{margin:0;height:100%;overflow:hidden;background:#000}
body{--c1:#000;--c2:#000;--c3:#fff;--dur:20s;--fade:500ms;perspective:1200px}
body.idle{cursor:none}
#bg,#vid,#ov,#cv,#au{position:absolute;inset:0;width:100%;height:100%}
#vid{object-fit:cover;display:none}#cv,#au{display:none;pointer-events:none}#au{overflow:hidden}
#au i{position:absolute;width:60vmax;height:60vmax;border-radius:50%;filter:blur(9vmax);opacity:.55;animation:drift var(--dur) ease-in-out infinite alternate}
#au i:nth-child(1){left:-15vmax;top:-20vmax;background:var(--c2)}
#au i:nth-child(2){right:-20vmax;bottom:-25vmax;background:var(--c3);animation-delay:calc(var(--dur) / -2)}
#au i:nth-child(3){left:25vw;top:30vh;width:45vmax;height:45vmax;background:var(--c2);opacity:.35;animation-delay:calc(var(--dur) / -4)}
@keyframes drift{from{transform:translate(0,0) scale(1)}to{transform:translate(14vw,10vh) scale(1.25)}}
#bg.shift{background-size:300% 300% !important;animation:shift var(--dur) ease-in-out infinite}
@keyframes shift{0%{background-position:0 50%}50%{background-position:100% 50%}100%{background-position:0 50%}}
body.black #bg,body.black #vid,body.black #ov,body.black #cv,body.black #au,body.black #logo,body.black #tick{display:none !important}
#verse,#clock{position:absolute;inset:0;opacity:0;pointer-events:none;color:#fff;text-shadow:0 .04em .14em rgba(0,0,0,.65);will-change:opacity,transform,filter,clip-path;backface-visibility:hidden}
#verse.on,#clock.on{opacity:1;pointer-events:auto}
#verse{display:flex;flex-direction:column;box-sizing:border-box;padding:6vh 7vw}
#box{flex:1;min-height:0;display:flex;align-items:center;justify-content:center}
#txt{width:100%;text-align:center;line-height:1.25;overflow-wrap:anywhere;font-size:40px}
#ref{text-align:center;font-size:4.5vh;padding-top:2vh;font-weight:600}
#clock{display:flex;flex-direction:column;align-items:center;justify-content:center;box-sizing:border-box;padding:5vh 5vw;text-align:center}
#time{font-size:24vh;font-weight:300;font-variant-numeric:tabular-nums;line-height:1}
#an{display:none;overflow:visible}#an line{stroke:currentColor;stroke-linecap:round}#an #sh{stroke:#f5c542}
#title{font-weight:600;margin-bottom:2vh;display:none}
#date{margin-top:2vh;text-transform:capitalize;opacity:.9}
#cd{margin-top:2.5vh;color:#f5c542;font-variant-numeric:tabular-nums}
#logo{position:fixed;display:none;max-width:40vw;object-fit:contain;filter:drop-shadow(0 2px 6px #0008)}
#tick{position:fixed;left:0;right:0;bottom:0;height:6vh;display:none;align-items:center;overflow:hidden;background:rgba(0,0,0,.55);color:#fff;font-size:3.4vh}
#tk{display:inline-block;white-space:nowrap}
@keyframes mq{from{transform:translateX(100vw)}to{transform:translateX(-100%)}}
#fsb{position:fixed;right:14px;bottom:8vh;z-index:9;opacity:0;transition:opacity .3s;background:#0008;color:#fff;border:1px solid #fff4;border-radius:8px;padding:8px 12px;cursor:pointer}
body:not(.idle) #fsb{opacity:.85}
#bgs{position:absolute;inset:0;transition:opacity calc(var(--fade,350ms) / 2) ease}
#brand{height:12vh;width:auto;margin-bottom:2.5vh;opacity:.92;display:none;filter:drop-shadow(0 .4vh 1.2vh rgba(0,0,0,.45))}
</style>
<body class="idle"><div id="bgs"><div id="bg"></div><div id="au"><i></i><i></i><i></i></div><canvas id="cv"></canvas><video id="vid" muted loop playsinline></video><div id="ov"></div></div>
<div id="verse"><div id="box"><div id="txt"></div></div><div id="ref"></div></div>
<div id="clock"><img id="brand" src="/logo.png" alt=""><div id="title"></div><div id="time"></div><svg id="an" viewBox="-100 -100 200 200"></svg><div id="date"></div><div id="cd"></div></div>
<img id="logo" alt=""><div id="tick"><span id="tk"></span></div>
<button id="fsb">⛶ Fullscreen (F)</button>
<script>
const $=s=>document.querySelector(s),txt=$('#txt'),box=$('#box'),vid=$('#vid'),vEl=$('#verse'),cEl=$('#clock');let S=null,raf=0,ckey='',lastKey='',vAnim=null,cAnim=null;
const DS={long:{weekday:'long',day:'numeric',month:'long',year:'numeric'},short:{weekday:'short',day:'numeric',month:'short'},num:{day:'2-digit',month:'2-digit',year:'numeric'}};
const POS={c:['center','center'],tl:['flex-start','flex-start'],tr:['flex-end','flex-start'],bl:['flex-start','flex-end'],br:['flex-end','flex-end'],bc:['center','flex-end']};

const FX={
 'fade':       {in:{opacity:[0,1]},out:{opacity:[1,0]}},
 'slide-up':   {in:{opacity:[0,1],transform:['translateY(44px)','none']},out:{opacity:[1,0],transform:['none','translateY(-32px)']}},
 'slide-down': {in:{opacity:[0,1],transform:['translateY(-44px)','none']},out:{opacity:[1,0],transform:['none','translateY(32px)']}},
 'slide-left': {in:{opacity:[0,1],transform:['translateX(60px)','none']},out:{opacity:[1,0],transform:['none','translateX(-45px)']}},
 'slide-right':{in:{opacity:[0,1],transform:['translateX(-60px)','none']},out:{opacity:[1,0],transform:['none','translateX(45px)']}},
 'push-up':    {in:{opacity:[0,1],transform:['translateY(18vh)','none']},out:{opacity:[1,0],transform:['none','translateY(-18vh)']}},
 'push-left':  {in:{opacity:[0,1],transform:['translateX(18vw)','none']},out:{opacity:[1,0],transform:['none','translateX(-18vw)']}},
 'push-right': {in:{opacity:[0,1],transform:['translateX(-18vw)','none']},out:{opacity:[1,0],transform:['none','translateX(18vw)']}},
 'zoom-in':    {in:{opacity:[0,1],transform:['scale(.86)','none']},out:{opacity:[1,0],transform:['none','scale(1.08)']}},
 'zoom-out':   {in:{opacity:[0,1],transform:['scale(1.16)','none']},out:{opacity:[1,0],transform:['none','scale(.9)']}},
 'pop':        {ease:'cubic-bezier(.34,1.56,.64,1)',in:{opacity:[0,1],transform:['scale(.76)','none']},out:{opacity:[1,0],transform:['none','scale(.86)']}},
 'shrink':     {in:{opacity:[0,1],transform:['scale(1.3)','none']},out:{opacity:[1,0],transform:['none','scale(.75)']}},
 'blur':       {in:{opacity:[0,1],filter:['blur(18px)','blur(0px)']},out:{opacity:[1,0],filter:['blur(0px)','blur(14px)']}},
 'blur-zoom':  {in:{opacity:[0,1],filter:['blur(16px)','blur(0px)'],transform:['scale(.92)','none']},out:{opacity:[1,0],filter:['blur(0px)','blur(14px)'],transform:['none','scale(1.06)']}},
 'reveal-h':   {in:{opacity:[0,1],clipPath:['inset(0 50% 0 50%)','inset(0 0% 0 0%)']},out:{opacity:[1,0],clipPath:['inset(0 0% 0 0%)','inset(0 50% 0 50%)']}},
 'reveal-v':   {in:{opacity:[0,1],clipPath:['inset(50% 0 50% 0)','inset(0% 0 0% 0)']},out:{opacity:[1,0],clipPath:['inset(0% 0 0% 0)','inset(50% 0 50% 0)']}},
 'cinema':     {in:{opacity:[0,1],clipPath:['inset(46% 0 46% 0)','inset(0% 0 0% 0)'],transform:['scale(1.05)','none']},out:{opacity:[1,0],clipPath:['inset(0% 0 0% 0)','inset(46% 0 46% 0)']}},
 'flip-x':     {in:{opacity:[0,1],transform:['perspective(1000px) rotateX(70deg)','perspective(1000px) rotateX(0deg)']},out:{opacity:[1,0],transform:['perspective(1000px) rotateX(0deg)','perspective(1000px) rotateX(-60deg)']}},
 'flip-y':     {in:{opacity:[0,1],transform:['perspective(1000px) rotateY(-70deg)','perspective(1000px) rotateY(0deg)']},out:{opacity:[1,0],transform:['perspective(1000px) rotateY(0deg)','perspective(1000px) rotateY(60deg)']}},
 'tilt':       {in:{opacity:[0,1],transform:['perspective(900px) rotateX(24deg) translateY(34px) scale(.94)','none']},out:{opacity:[1,0],transform:['none','perspective(900px) rotateX(-18deg) translateY(-24px)']}},
 'rotate':     {in:{opacity:[0,1],transform:['rotate(-5deg) scale(.92)','none']},out:{opacity:[1,0],transform:['none','rotate(4deg) scale(.94)']}},
 'swing':      {ease:'cubic-bezier(.25,1.45,.5,1)',in:{opacity:[0,1],transformOrigin:['50% 0','50% 0'],transform:['rotate(8deg)','rotate(0deg)']},out:{opacity:[1,0],transform:['none','translateY(20px)']}},
 'drop':       {ease:'cubic-bezier(.34,1.45,.64,1)',in:{opacity:[0,1],transform:['translateY(-70px) scale(.95)','none']},out:{opacity:[1,0],transform:['none','translateY(50px)']}},
 'none':       null
};

function runAnim(el,kf,ms,ease){
 if(!el.animate||ms<=0||!kf)return Promise.resolve();
 return el.animate(kf,{duration:ms,easing:ease||'cubic-bezier(.22,1,.36,1)',fill:'none'}).finished.catch(()=>{});
}

(function(){let h='';for(let i=0;i<12;i++)h+=`<line x1="0" y1="-88" x2="0" y2="${i%3?-80:-72}" stroke-width="${i%3?2:4}" transform="rotate(${i*30})"/>`;
 $('#an').innerHTML=h+'<line id="hh" y2="-48" stroke-width="7"/><line id="mh" y2="-72" stroke-width="5"/><line id="sh" y2="-80" stroke-width="2"/>'})();
function canvas(kind,s){cancelAnimationFrame(raf);const c=$('#cv'),x=c.getContext('2d'),spd=s.animSpeed;c.width=innerWidth;c.height=innerHeight;
 const st=kind==='stars',P=Array.from({length:st?140:26},()=>({x:Math.random(),y:Math.random(),r:st?Math.random()*1.6+.4:Math.random()*60+20,v:Math.random()*.6+.2,p:Math.random()*6}));let last=0;
 (function f(t){raf=requestAnimationFrame(f);if(t-last<33)return;last=t;x.clearRect(0,0,c.width,c.height);
  P.forEach(p=>{p.y-=p.v*.0004*spd*(st?.4:1);if(p.y<-.1)p.y=1.1;x.globalAlpha=st?.4+.6*Math.abs(Math.sin(t/1000*spd+p.p)):.12;
   x.fillStyle=st?'#fff':s.color3;x.beginPath();x.arc(p.x*c.width,p.y*c.height,p.r,0,7);x.fill()})})()}
function paintBg(s){const bg=$('#bg'),kind=s.bgType==='animated'?s.anim:'';let isVid=false;const b=document.body.style;
 b.setProperty('--c1',s.color1);b.setProperty('--c2',s.color2);b.setProperty('--c3',s.color3);b.setProperty('--dur',(20/s.animSpeed)+'s');b.setProperty('--fade',(s.fade??500)+'ms');
 bg.className=kind==='shift'?'shift':'';
 if(s.bgType==='gradient'||kind==='stars'||kind==='bokeh')bg.style.background=`linear-gradient(${s.angle}deg,${s.color1},${s.color2})`;
 else if(kind==='shift')bg.style.background=`linear-gradient(${s.angle}deg,${s.color1},${s.color2},${s.color3},${s.color1})`;
 else if(s.bgType==='media'&&s.media){const u='/media/'+encodeURIComponent(s.media);
  if(/\.(mp4|webm|ogv|mkv|mov)$/i.test(s.media)){isVid=true;bg.style.background='#000';if(vid.dataset.src!==u){vid.src=u;vid.dataset.src=u;vid.play().catch(()=>{})}}
  else bg.style.background=`#000 center/cover no-repeat url("${u}")`}
 else bg.style.background=s.color1;
 $('#au').style.display=kind==='aurora'?'block':'none';
 if(kind==='stars'||kind==='bokeh'){const k=kind+s.color3+s.animSpeed;if(k!==ckey){ckey=k;canvas(kind,s)}$('#cv').style.display='block'}
 else{cancelAnimationFrame(raf);ckey='';$('#cv').style.display='none'}
 vid.style.display=isVid?'block':'none';if(!isVid&&vid.dataset.src){vid.removeAttribute('src');vid.load();vid.dataset.src=''}
 $('#ov').style.background=`rgba(0,0,0,${s.overlay})`}
let bgSig='',bgTok=0,bgFirst=true;
function applyBg(s,vis){const I=!vis&&s.idleBg,g=k=>I?s['i'+k]:s[k],
 c={...s,bgType:g('bgType'),anim:g('anim'),animSpeed:g('animSpeed'),color1:g('color1'),color2:g('color2'),color3:g('color3'),angle:g('angle'),media:g('media'),overlay:g('overlay')},
 sig=JSON.stringify([c.bgType,c.anim,c.animSpeed,c.color1,c.color2,c.color3,c.angle,c.media]),box=$('#bgs'),tok=++bgTok;
 if(bgFirst||sig===bgSig||!(s.fade>0)){bgFirst=false;paintBg(c);bgSig=sig;box.style.opacity=1;return}
 box.style.opacity=0;setTimeout(()=>{if(tok!==bgTok)return;paintBg(c);bgSig=sig;box.style.opacity=1},s.fade/2)}
function fit(){if(!S)return;let lo=12,hi=innerHeight*S.settings.maxFont/100;
 for(let i=0;i<14;i++){const m=(lo+hi)/2;txt.style.fontSize=m+'px';
  if(txt.offsetHeight<=box.clientHeight&&txt.scrollWidth<=box.clientWidth)lo=m;else hi=m}
 txt.style.fontSize=lo+'px'}
function tick(){if(!S)return;const s=S.settings,d=new Date(),o={hour:s.format24?'2-digit':'numeric',minute:'2-digit',hour12:!s.format24};
 if(s.showSeconds)o.second='2-digit';let t=d.toLocaleTimeString('ro-RO',o);if(s.blinkColon&&d.getSeconds()%2)t=t.replace(':',' ');
 $('#time').textContent=t;$('#date').textContent=d.toLocaleDateString('ro-RO',DS[s.dateStyle]||DS.long);
 const sec=d.getSeconds(),m=d.getMinutes(),r=(id,a)=>$(id).setAttribute('transform','rotate('+a+')');
 r('#hh',(d.getHours()%12+m/60)*30);r('#mh',(m+sec/60)*6);r('#sh',sec*6);$('#sh').style.display=s.showSeconds?'':'none';
 let cd='';if(s.cdOn&&/^\d\d:\d\d$/.test(s.cdTime)){const[h,mm]=s.cdTime.split(':').map(Number),g=new Date(d);g.setHours(h,mm,0,0);const ms=g-d;
  if(ms>0){const n=Math.floor(ms/1000),H=Math.floor(n/3600),M=Math.floor(n%3600/60),p=x=>String(x).padStart(2,'0');cd=(s.cdLabel?s.cdLabel+' ':'')+(H?H+':':'')+p(M)+':'+p(n%60)}}
 $('#cd').textContent=cd}
function setVerseContent(label,text){txt.textContent=text;$('#ref').textContent=label;fit()}
let seq=0;
async function render(st){S=st;const s=st.settings,an=$('#an'),lg=$('#logo'),tk=$('#tick'),sp=$('#tk'),tickOn=s.tickOn&&s.tickText;applyBg(s,!!st.visible);
 document.body.classList.toggle('black',!st.visible&&s.idleMode==='black');
 const wantClock=!st.visible&&s.idleMode==='clock',wantVerse=!!st.visible;
 vEl.style.color=s.textColor;vEl.style.fontFamily=s.fontFamily;
 vEl.style.padding=`${s.margin*.8}vh ${s.margin}vw ${s.margin*.8+(tickOn?7:0)}vh`;txt.style.textAlign=$('#ref').style.textAlign=s.align;
 $('#ref').style.color=s.labelColor;$('#ref').style.display=s.showLabel?'block':'none';
 cEl.style.color=s.clockColor;cEl.style.fontFamily=s.clockFont||s.fontFamily;const P=POS[s.clockPos]||POS.c;cEl.style.alignItems=P[0];cEl.style.justifyContent=P[1];
 const al=s.clockStyle==='analog';$('#time').style.display=al?'none':'block';$('#time').style.fontSize=s.clockSize+'vh';
 an.style.display=al?'block':'none';an.style.width=an.style.height=(s.clockSize*1.8)+'vh';
 $('#date').style.fontSize=Math.max(3,s.clockSize*.19)+'vh';$('#date').style.display=s.showDate?'block':'none';
 $('#cd').style.fontSize=Math.max(3.5,s.clockSize*.22)+'vh';
 $('#brand').style.display=s.idleLogo?'block':'none';$('#title').textContent=s.title;$('#title').style.display=s.title?'block':'none';$('#title').style.fontSize=s.titleSize+'vh';
 if(s.logoOn&&s.logoFile){lg.src='/media/'+encodeURIComponent(s.logoFile);lg.style.display='block';lg.style.height=s.logoSize+'vh';
  lg.style.top=s.logoPos[0]==='t'?'3vh':'auto';lg.style.bottom=s.logoPos[0]==='b'?(tickOn?'9vh':'3vh'):'auto';
  lg.style.left=s.logoPos[1]==='l'?'3vw':'auto';lg.style.right=s.logoPos[1]==='r'?'3vw':'auto'}else lg.style.display='none';
 if(tickOn){tk.style.display='flex';if(sp.textContent!==s.tickText||sp.dataset.v!=s.tickSpeed){sp.textContent=s.tickText;sp.dataset.v=s.tickSpeed;
  sp.style.animation='none';void sp.offsetWidth;sp.style.animation='mq '+(innerWidth+sp.offsetWidth)/(s.tickSpeed*40)+'s linear infinite'}}else tk.style.display='none';

 const fx=FX[s.transition]||FX.fade,dur=s.transition==='none'?0:(s.fade??500);
 const key=wantVerse?(st.label+'\n'+st.text):'';
 const wasVerse=vEl.classList.contains('on'),wasClock=cEl.classList.contains('on');
 const mySeq=++seq;

 if(wantVerse&&wasVerse&&lastKey!==key){
  lastKey=key;
  if(fx&&dur>0)await runAnim(vEl,fx.out,Math.round(dur*0.42),'ease-in');
  if(mySeq!==seq)return;
  setVerseContent(st.label,st.text);
  if(fx&&dur>0)runAnim(vEl,fx.in,Math.round(dur*0.65),fx.ease);
 }else if(wantVerse&&!wasVerse){
  lastKey=key;
  if(wasClock){cEl.classList.remove('on');if(fx&&dur>0)runAnim(cEl,fx.out,Math.round(dur*0.4),'ease-in')}
  setVerseContent(st.label,st.text);
  vEl.classList.add('on');
  if(fx&&dur>0)runAnim(vEl,fx.in,dur,fx.ease);
 }else if(!wantVerse&&wasVerse){
  lastKey='';
  if(fx&&dur>0)await runAnim(vEl,fx.out,Math.round(dur*0.45),'ease-in');
  if(mySeq!==seq)return;
  vEl.classList.remove('on');
  if(wantClock&&!wasClock){cEl.classList.add('on');if(fx&&dur>0)runAnim(cEl,fx.in,dur,fx.ease)}
 }else{
  lastKey=key;
  if(wantVerse)setVerseContent(st.label,st.text);
  vEl.classList.toggle('on',wantVerse);
  if(wantClock&&!wasClock){cEl.classList.add('on');if(fx&&dur>0)runAnim(cEl,fx.in,dur,fx.ease)}
  else cEl.classList.toggle('on',wantClock);
 }
 tick()}
window.previewTransition=async function(tr){
 if(!S)return;const fx=FX[tr]||FX.fade,dur=tr==='none'?0:(S.settings.fade??500);
 if(S.visible&&vEl.classList.contains('on')){
  if(fx&&dur>0){await runAnim(vEl,fx.out,Math.round(dur*0.42),'ease-in');runAnim(vEl,fx.in,Math.round(dur*0.65),fx.ease)}
 }else{
  const wasC=cEl.classList.contains('on');cEl.classList.remove('on');
  setVerseContent('Ioan 3:16','Fiindcă atât de mult a iubit Dumnezeu lumea, că a dat pe Singurul Lui Fiu…');
  vEl.classList.add('on');
  if(fx&&dur>0)await runAnim(vEl,fx.in,dur,fx.ease);
  await new Promise(r=>setTimeout(r,650));
  if(S.visible)return;
  if(fx&&dur>0)await runAnim(vEl,fx.out,Math.round(dur*0.45),'ease-in');
  vEl.classList.remove('on');
  if(wasC||S.settings.idleMode==='clock'){cEl.classList.add('on');if(fx&&dur>0)runAnim(cEl,fx.in,dur,fx.ease)}
 }
};
new EventSource('/api/events').onmessage=e=>render(JSON.parse(e.data));
addEventListener('resize',()=>{ckey='';if(S){applyBg(S.settings,!!S.visible);fit()}});document.fonts&&document.fonts.ready.then(fit);setInterval(tick,1000);
function fs(){document.fullscreenElement?document.exitFullscreen():document.documentElement.requestFullscreen().catch(()=>{})}
$('#fsb').onclick=fs;addEventListener('dblclick',fs);addEventListener('keydown',e=>{if(e.key==='f'||e.key==='F')fs()});
let hid;addEventListener('mousemove',()=>{document.body.classList.remove('idle');clearTimeout(hid);hid=setTimeout(()=>document.body.classList.add('idle'),2000)});
</script></html>"""

# ---------------------------------------------------------------- TUI (ANSI, fără dependențe)
FONTS = ["Georgia, serif", "system-ui, sans-serif", "'Times New Roman', serif",
         "Arial, sans-serif", "'Courier New', monospace"]
ITEMS = [
    ("idleMode", "Mod idle", "choice", ["clock", "black"]),
    ("idleBg", "Fundal separat idle", "bool", None),
    ("transition", "Stil tranziție", "choice", [t[0] for t in TRANSITIONS]),
    ("fade", "Durată tranziție (ms)", "num", (0, 2000, 50)),
    ("bgType", "Tip fundal", "choice", ["solid", "gradient", "animated", "media"]),
    ("anim", "Animație", "choice", ["aurora", "shift", "stars", "bokeh"]),
    ("animSpeed", "Viteză animație", "num", (0.2, 3, 0.1)),
    ("color1", "Culoare 1", "color", None),
    ("color2", "Culoare 2", "color", None),
    ("color3", "Culoare accent", "color", None),
    ("angle", "Unghi gradient", "num", (0, 360, 15)),
    ("media", "Fișier media", "media", None),
    ("overlay", "Overlay", "num", (0, 0.9, 0.05)),
    ("textColor", "Culoare text", "color", None),
    ("labelColor", "Culoare referință", "color", None),
    ("showLabel", "Referință vizibilă", "bool", None),
    ("maxFont", "Mărime max font (vh)", "num", (4, 16, 1)),
    ("fontFamily", "Font", "choice", FONTS),
    ("clockStyle", "Stil ceas", "choice", ["digital", "analog"]),
    ("format24", "Format 24 de ore", "bool", None),
    ("showSeconds", "Arată secundele", "bool", None),
    ("showDate", "Arată data", "bool", None),
    ("clockSize", "Mărime ceas", "num", (8, 40, 2)),
    ("tickOn", "Banner derulant", "bool", None),
    ("cdOn", "Numărătoare inversă", "bool", None),
]
GROUPS = {"idleMode": "Afișare", "bgType": "Fundal", "textColor": "Text", "clockStyle": "Ceas și widgeturi"}
RST, BOLD, DIM = "\x1b[0m", "\x1b[1m", "\x1b[2m"


def rgb(h, bg=False):
    h = h.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    return "\x1b[%d;2;%d;%d;%dm" % (48 if bg else 38, r, g, b)


ACC, GOLD, GREEN, SELBG = rgb("#3d8bff"), rgb("#f5c542"), rgb("#4cd37b"), rgb("#26457d", True)


def _api(path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request("http://127.0.0.1:%d%s" % (PORT, path), data=data,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=2) as r:
        return json.loads(r.read())


class Keys:
    """Citire taste brută, portabilă: Windows (msvcrt) și Linux/macOS (termios)."""

    def __enter__(self):
        if os.name == "nt":
            os.system("")
        else:
            import termios, tty
            self.fd = sys.stdin.fileno()
            self.old = termios.tcgetattr(self.fd)
            tty.setcbreak(self.fd)
        sys.stdout.write("\x1b[?1049h\x1b[?25l")
        sys.stdout.flush()
        return self

    def __exit__(self, *a):
        sys.stdout.write("\x1b[?25h\x1b[?1049l")
        sys.stdout.flush()
        if os.name != "nt":
            import termios
            termios.tcsetattr(self.fd, termios.TCSADRAIN, self.old)

    def get(self, timeout=0.4):
        if os.name == "nt":
            import msvcrt, time
            end = time.time() + timeout
            while time.time() < end:
                if msvcrt.kbhit():
                    c = msvcrt.getwch()
                    if c in ("\x00", "\xe0"):
                        return {"H": "up", "P": "down", "K": "left", "M": "right"}.get(msvcrt.getwch(), "")
                    return {"\r": "enter", "\x1b": "esc", "\x08": "bs", "\x03": "q"}.get(c, c)
                time.sleep(0.03)
            return None
        import select
        if not select.select([self.fd], [], [], timeout)[0]:
            return None
        c = os.read(self.fd, 8).decode(errors="ignore")
        if c.startswith(("\x1b[", "\x1bO")):
            return {"A": "up", "B": "down", "D": "left", "C": "right"}.get(c[2:3], "")
        if c == "\x1b":
            return "esc"
        return {"\n": "enter", "\r": "enter", "\x7f": "bs", "\x08": "bs"}.get(c[:1], c[:1])


def fmt(it, val):
    kind = it[2]
    if kind == "bool":
        return (GREEN + "● DA" if val else DIM + "○ NU") + RST
    if kind == "color":
        return rgb(val) + "████" + RST + " " + str(val)
    if kind == "num":
        lo, hi, _ = it[3]
        n = int(round((float(val) - lo) / (hi - lo) * 14))
        return ACC + "█" * n + DIM + "░" * (14 - n) + RST + " " + str(val)
    if kind == "media":
        return str(val) if val else DIM + "—" + RST
    return "‹ " + str(val).split(",")[0].strip("'") + " ›"


def render(st, info, sel, msg):
    w = max(52, min(shutil.get_terminal_size((80, 24)).columns, 84))
    s, o = st.get("settings", {}), ["\x1b[H"]

    def add(t=""):
        o.append(t + "\x1b[K\r\n")

    head = rgb("#17274a", True)
    add(head + BOLD + GOLD + " Scriptora ".ljust(15) + RST + head + ACC + ("http://127.0.0.1:%d" % PORT).ljust(w - 15) + RST)
    add(DIM + " Biblie: %s · %s versete · conexiuni /live: %s" % (str(info.get("name") or "—")[:34], info.get("verses", "?"), info.get("clients", "?")) + RST)
    add(" Pe ecran: " + (GOLD + str(st.get("label", "")) + RST if st.get("visible") else DIM + "nimic proiectat" + RST))
    add()
    lines, sel_i = [], 0
    for i, it in enumerate(ITEMS):
        if it[0] in GROUPS:
            g = GROUPS[it[0]]
            lines.append(ACC + BOLD + " ── " + g + " " + "─" * (w - 7 - len(g)) + RST)
        text = ("▸ " if i == sel else "  ") + it[1].ljust(24) + fmt(it, s.get(it[0], ""))
        if i == sel:
            sel_i = len(lines)
            text = SELBG + text.replace(RST, RST + SELBG) + "\x1b[K" + RST
        lines.append(" " + text)
    avail = max(8, shutil.get_terminal_size((80, 24)).lines - 8)
    start = max(0, min(sel_i - avail // 2, len(lines) - avail))
    for ln in lines[start:start + avail]:
        add(ln)
    add(DIM + ("  ↕ derulează pentru mai multe setări" if len(lines) > avail else "") + RST)
    add()
    add(DIM + " ↑↓ alege  ←→ schimbă  Enter editează  x ascunde verset  d implicite  q ieșire" + RST)
    add(GOLD + " " + msg + RST)
    o.append("\x1b[J")
    return "".join(o)


def new_value(it, val, delta):
    kind, opt = it[2], it[3]
    if kind == "bool":
        return not val
    if kind in ("choice", "media"):
        opts = opt if kind == "choice" else [""] + _api("/api/media")
        i = opts.index(val) if val in opts else 0
        return opts[(i + delta) % len(opts)]
    if kind == "num":
        lo, hi, step = opt
        v = min(hi, max(lo, round(float(val) + delta * step, 2)))
        return int(v) if isinstance(step, int) else v
    return val


def read_line(keys, prompt):
    row, buf = shutil.get_terminal_size((80, 24)).lines, ""
    while True:
        sys.stdout.write("\x1b[%d;1H\x1b[2K%s%s%s%s\x1b[?25h" % (row, GOLD, prompt, RST, buf))
        sys.stdout.flush()
        k = keys.get(1)
        if k == "enter":
            break
        if k == "esc":
            buf = ""
            break
        if k == "bs":
            buf = buf[:-1]
        elif k and len(k) == 1:
            buf += k
    sys.stdout.write("\x1b[?25l")
    return buf.strip()


def tui():
    sel, msg = 0, ""
    with Keys() as keys:
        while True:
            try:
                st, info = _api("/api/state"), _api("/api/info")
            except Exception:
                st, info, msg = {"settings": {}}, {}, "Serverul nu răspunde."
            sys.stdout.write(render(st, info, sel, msg))
            sys.stdout.flush()
            k = keys.get()
            if k is None:
                continue
            msg, it, s = "", ITEMS[sel], st.get("settings", {})
            try:
                if k in ("q", "Q"):
                    return
                elif k in ("up", "k"):
                    sel = (sel - 1) % len(ITEMS)
                elif k in ("down", "j"):
                    sel = (sel + 1) % len(ITEMS)
                elif k in ("left", "right", "h", "l", " ") and it[2] != "color":
                    _api("/api/state", {"settings": {it[0]: new_value(it, s.get(it[0], ""), -1 if k in ("left", "h") else 1)}})
                elif k == "enter":
                    if it[2] == "color":
                        raw = read_line(keys, " %s (#rrggbb): " % it[1])
                        if re.fullmatch(r"#[0-9a-fA-F]{6}", raw):
                            _api("/api/state", {"settings": {it[0]: raw.lower()}})
                        elif raw:
                            msg = "Format invalid (folosește #rrggbb)."
                    else:
                        _api("/api/state", {"settings": {it[0]: new_value(it, s.get(it[0], ""), 1)}})
                elif k in ("x", "X"):
                    _api("/api/state", {"visible": False})
                elif k in ("d", "D"):
                    _api("/api/state", {"settings": {k: v for k, v in DEFAULTS.items() if k != "ui"}})
                    msg = "Setări resetate la valorile implicite."
            except Exception as e:
                msg = "Eroare: %s" % e


def main():
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except Exception:
            pass
    interactive = sys.stdin.isatty() and sys.stdout.isatty() and "--no-tui" not in sys.argv
    if not interactive:
        add_console_log()
        print("Scriptora %s pe http://127.0.0.1:%d  (Biblie: %s)" % (APP_VERSION, PORT, BIBLE_NAME or "niciuna – importă una din aplicație"))
        app.run(host="127.0.0.1", port=PORT, threaded=True, debug=False)
        return
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    try:
        srv = make_server("127.0.0.1", PORT, app, threaded=True)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
    except OSError:
        pass
    try:
        tui()
    except KeyboardInterrupt:
        pass


# ---------------------------------------------------------------- logo Scriptora (PNG încorporat)
LOGO_B64 = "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"
ICON_B64 = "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"
LOGO_PNG, ICON_PNG = base64.b64decode(LOGO_B64), base64.b64decode(ICON_B64)


if __name__ == "__main__":
    main()
