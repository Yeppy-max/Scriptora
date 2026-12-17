#!/usr/bin/env bash
# Construiește Scriptora pe Arch Linux.
#   bash build-arch.sh            -> doar AppImage (nativ)
#   bash build-arch.sh exe        -> .exe pentru Windows 10/11 (prin Wine)
#   bash build-arch.sh win7       -> .exe pentru Windows 7 (Electron 22 + Python 3.8, prin Wine)
#   bash build-arch.sh all        -> AppImage + exe (Windows 10/11)
# Rezultatul apare în dist/ (și dist-win7/ pentru Windows 7).
set -euo pipefail
cd "$(dirname "$0")"
WHAT="${1:-appimage}"
want() { [[ "$WHAT" == "all" || "$WHAT" == "$1" ]]; }

echo "==> 1/5  Pachete de sistem (cere parola sudo)"
sudo pacman -S --needed --noconfirm nodejs npm python python-pip fuse2 unzip curl
if want exe || want win7; then sudo pacman -S --needed --noconfirm wine; fi

echo "==> 2/5  Dependențe Node (electron + electron-builder)"
npm install --save-dev electron electron-builder

echo "==> 3/5  Mediu Python pentru PyInstaller (Linux)"
python -m venv .venv
.venv/bin/pip install --upgrade pip flask pyinstaller

if want appimage; then
  echo "==> 4/5  AppImage: server împachetat + aplicația"
  rm -rf server-dist
  .venv/bin/pyinstaller --noconfirm --onefile --name scriptora-server --distpath server-dist server/bibleshow.py
  npx electron-builder --linux --x64 --publish never
fi

winbuild() {  # $1 = versiune Python, $2 = folder Python în Wine, $3.. = pachete pip
  export WINEPREFIX="$PWD/.wine-py-$1" WINEARCH=win64 WINEDEBUG=-all
  local PYVER="$1" PYDIR="$2"; shift 2
  if [[ ! -f "$WINEPREFIX/.python-instalat" ]]; then
    curl -fL -o /tmp/python-win.exe "https://www.python.org/ftp/python/$PYVER/python-$PYVER-amd64.exe"
    wineboot -u
    wine /tmp/python-win.exe /quiet InstallAllUsers=0 Include_launcher=0 Include_test=0
    touch "$WINEPREFIX/.python-instalat"
  fi
  local WINPY
  WINPY="$(find "$WINEPREFIX/drive_c/users" -ipath "*/Programs/Python/$PYDIR/python.exe" | head -1)"
  [[ -n "$WINPY" ]] || { echo "Nu găsesc python.exe în Wine."; exit 1; }
  wine "$WINPY" -m pip install --upgrade pip "$@"
  rm -rf server-dist
  wine "$WINPY" -m PyInstaller --noconfirm --onefile --name scriptora-server --distpath server-dist server/bibleshow.py
  [[ -f server-dist/scriptora-server.exe ]] || { echo "Serverul .exe nu s-a creat."; exit 1; }
}

if want exe; then
  echo "==> 5/5  .exe (Windows 10/11): Python pentru Windows în Wine, apoi aplicația"
  winbuild 3.12.8 Python312 flask pyinstaller
  npx electron-builder --win --x64 --publish never
fi
if want win7; then
  echo "==> 5/5  .exe (Windows 7): Python 3.8 + Electron 22 în Wine"
  winbuild 3.8.10 Python38 "flask<3.1" "pyinstaller==5.13.2"
  npm install --no-save electron@22.3.27 electron-builder
  npm run dist:win7
fi

echo; echo "Gata. Rezultate:"; ls -lh dist/*.AppImage dist/*.exe dist-win7/*.exe 2>/dev/null || true
