# Scriptora

Aplicație desktop pentru proiecția versetelor biblice (fosta BibleShow). Server local Flask + panou de control + ecran de
proiecție `/live`, ambalate în Electron. Linux (AppImage), Windows 7/10/11 (.exe), macOS (.dmg).

> **Nume interne păstrate intenționat:** `bibleshow.py`, `bibleshow_app.py` și modulul `bibleshow` rămân cu numele vechi,
> ca să nu se strice lansatoarele și scripturile existente. Tot ce vede utilizatorul (ferestre, meniuri, executabile,
> pachete, iconițe) se numește Scriptora.

## Prima pornire și importul Bibliei
La prima pornire, dacă nu există nicio Biblie, apare ecranul **„Bine ai venit în Scriptora”** cu butonul **Importă Biblia**
(sau tragi fișierul în fereastră). Format acceptat: **Zefania XML (.xml)**. Fișierul este validat înainte de orice modificare:
XML valid, rădăcina `XMLBIBLE`, **toate cele 66 de cărți**, capitole fără goluri, versete completate. O Biblie incompletă sau
invalidă nu se activează; apare un mesaj clar și poți încerca din nou. Fișierele care declară entități XML (`<!ENTITY`) sunt respinse.

**Setări → Biblie** (prima filă): Biblia instalată (nume, fișier original, format, cărți/capitole/versete, data), butoanele
**Importă Biblia**, **Schimbă Biblia**, **Elimină Biblia** și lista Bibliilor instalate. Importul se face în două etape (validare, apoi
confirmare); Biblia veche rămâne neatinsă până când confirmi schimbarea și nu e nevoie de repornire. Dacă elimini singura Biblie, se
revine imediat la ecranul de import. Meniul **Fișier → Biblie…** deschide aceeași secțiune.

## Unde se păstrează datele (în afara aplicației)
| Sistem | Folder |
|---|---|
| Linux | `~/.local/share/Scriptora/` (Biblii în `bibles/`) |
| Windows | `%APPDATA%\Scriptora\` (Biblii în `bibles\`) |
| macOS | `~/Library/Application Support/Scriptora/` |

Conține: `bibles/` (Bibliile + `library.json`), `settings.json`, `media/` (fundaluri), `logs/scriptora.log`. Rămân intacte la
actualizare, reinstalare sau mutarea aplicației. Alt folder: variabila `SCRIPTORA_DATA`. Scrierile se fac atomic (fișier temporar + înlocuire).
**Migrare automată:** la prima pornire, setările, fundalurile și Biblia din structura veche (BibleShow: `~/.config/BibleShow/data`,
`%APPDATA%\BibleShow\data`, fișiere lângă `bibleshow.py`) se copiază o singură dată în folderul nou.

## Fundal separat: afișare / idle
**Setări → Fundal** are comutatorul *Când se afișează un verset* / *Când nu e afișat nimic*. Fundalul idle (opțional, bifezi „Folosește un
fundal separat”) apare cu ceasul și widgeturile după Esc / Ascunde; cel de afișare se poate schimba oricând, chiar cu versetul pe ecran,
și se aplică imediat. Panoul **Teme și fundaluri** are același comutator (Afișare / Idle). Tranziția dintre ele folosește durata din
„Tranziție (ms)”. Fără bifă, comportamentul rămâne cel de dinainte.

## Tranziții pentru verse și meniul de setări
**Setări → Afișare → Stil tranziție:** 24 de stiluri (Fade, Slide ↑↓←→, Push, Zoom in/out, Pop elastic, Shrink, Blur, Blur + Zoom, Reveal,
Cinema, Flip 3D X/Y, Tilt 3D, Rotate, Swing, Drop, Fără). Click pe un stil îl aplică și rulează o demonstrație în previzualizarea din Monitor
(„Testează” o repetă). Același stil se poate alege din panoul AutoPlay; durata se reglează din „Durată tranziție”. Animațiile rulează pe
ecranul `/live` (Web Animations API): verset → verset, ceas → verset și verset → ceas.

Meniul de setări are bară laterală cu iconițe, **căutare în setări** (caută în toate filele, inclusiv în Biblie), taste **1–9 și 0** pentru
file (când nu scrii într-un câmp), comutatoare, valori cu unități (%, vh, ms) și apariție în cascadă; pe telefon filele trec pe un rând.

## Rulare în dezvoltare (cu Python)
Node.js 18+, Python 3 și `pip install flask`:

    npm install --save-dev electron electron-builder
    npm start

Doar serverul web (fără Electron): `python3 server/bibleshow.py` → `http://127.0.0.1:8000` (TUI în terminal; `--no-tui` fără).

## Construire
**GitHub Actions (cel mai simplu, merge și din telefon):** pune proiectul într-un repository GitHub, apoi **Actions → Build Scriptora →
Run workflow**. Rezultate (Artifacts): `scriptora-ubuntu-22.04` (AppImage), `scriptora-windows-latest` (`Scriptora Setup 1.1.0.exe` +
`Scriptora-Portable-1.1.0.exe`), `scriptora-macos-latest` (.dmg), `scriptora-windows7` (Windows 7).

**Pe calculator** (fiecare sistem își construiește varianta; serverul se împachetează cu PyInstaller, care nu face cross-build):

    pip install flask pyinstaller
    npm install --save-dev electron electron-builder
    npm run server        # server-dist/scriptora-server(.exe)
    npm run dist          # dist/

**Arch Linux:** `bash build-arch.sh appimage|exe|win7|all` (instalează pachetele, construiește AppImage nativ și .exe prin Wine).

**Windows 7/8/8.1:** ultima versiune Electron compatibilă este 22, cu Python 3.8:

    pip install "flask<3.1" "pyinstaller==5.13.2"
    npm install --save-dev electron@22.3.27 electron-builder
    npm run server && npm run dist:win7      # dist-win7/Scriptora-Win7-*.exe

Sintaxa Python a serverului este verificată pentru 3.8. Windows 10/11, Linux și macOS folosesc Electron/Python actuale.
AppImage: are nevoie de `libfuse2`; pe Ubuntu 24.04, dacă apare o eroare de sandbox, pornește cu `--no-sandbox`.

## Proiecția pe al doilea monitor
Meniul **Proiecție → Ecran pentru proiecție** (automat = primul monitor extern). Fereastra se deschide fullscreen, fără ramă; `F11`
comută fullscreen-ul. `SCRIPTORA_NOGPU=1` dezactivează accelerarea grafică pe calculatoare foarte vechi.

## Teste
    python3 tests/test_api.py    # 39 de verificări pe servere reale
    python3 tests/test_ui.py     # 48 de verificări în browser (pip install playwright && playwright install chromium)
Acoperă: prima pornire, import Zefania valid, XML invalid/incomplet/periculos, repornire, a doua Biblie, schimbare, eliminare,
păstrarea după actualizare/mutare, migrare din BibleShow, proiecția Live (SSE), fundal afișare/idle, cele 24 de tranziții, meniul de setări (căutare, taste 1–9).

## Ieșiri și loguri
Jurnalul serverului: `Ajutor → Jurnalul serverului`; jurnalul aplicației: `<date>/logs/scriptora.log`.
