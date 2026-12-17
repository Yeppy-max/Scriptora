import os


def build(FX, CODES, BN):
    """Creează fișierele de test: Biblii Zefania valide (A, B) și diverse fișiere invalide/incomplete."""
    def zefania(path, name, skip=(), gap_book=None, empty_verses=False, root="XMLBIBLE"):
        out = ['<?xml version="1.0" encoding="utf-8"?>\n<%s biblename="%s" type="x-bible">\n<INFORMATION><title>%s</title></INFORMATION>' % (root, name, name)]
        for n, code in enumerate(CODES, 1):
            if n in skip: continue
            out.append('<BIBLEBOOK bnumber="%d" bname="%s">' % (n, BN[code]))
            for c in (1, 3) if gap_book == n else (1, 2, 3):
                out.append('<CHAPTER cnumber="%d">' % c)
                for v in range(1, 5):
                    out.append('<VERS vnumber="%d">%s</VERS>' % (v, "" if empty_verses else "%s %s %d:%d – text de probă ăâîșț (%s)" % (name[:6], BN[code], c, v, name)))
                out.append('</CHAPTER>')
            out.append('</BIBLEBOOK>')
        out.append('</%s>' % root); open(path, "w", encoding="utf-8").write("\n".join(out))
    zefania(FX + "/A.xml", "Biblia Test A"); zefania(FX + "/B.xml", "Biblia Test B")
    zefania(FX + "/missing.xml", "Incompleta", skip=(31,)); zefania(FX + "/gap.xml", "Gap", gap_book=1)
    zefania(FX + "/wrongroot.xml", "X", root="bible"); zefania(FX + "/emptyverses.xml", "Goale", empty_verses=True)
    open(FX + "/malformed.xml", "w").write(open(FX + "/A.xml").read()[:5000])
    open(FX + "/html.xml", "w").write("<!DOCTYPE html><html><body><p>nu e o Biblie</body></html>")
    open(FX + "/entity.xml", "w").write('<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa"><!ENTITY b "&a;&a;&a;">]><XMLBIBLE>&b;</XMLBIBLE>')
    open(FX + "/empty.xml", "w").write(""); open(FX + "/notxml.xml", "w").write("Aceasta este doar o scrisoare.")



def ensure(fx_dir, app_path):
    import importlib.util, tempfile
    old = os.environ.get("SCRIPTORA_DATA"); os.environ["SCRIPTORA_DATA"] = tempfile.mkdtemp(prefix="fxdata-")
    spec = importlib.util.spec_from_file_location("bs_fx", app_path); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    if old is None: os.environ.pop("SCRIPTORA_DATA", None)
    else: os.environ["SCRIPTORA_DATA"] = old
    os.makedirs(fx_dir, exist_ok=True); build(fx_dir, m.CODES, m.NAMES)
