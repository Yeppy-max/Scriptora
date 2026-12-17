'use strict';
// Scriptora – aplicație desktop Electron.
// Pornește serverul local (scriptora-server împachetat sau `python bibleshow.py`), arată ecranul de pornire cu logo,
// apoi deschide panoul de control într-o fereastră proprie și fereastra de proiecție (/live) pe monitorul ales.
// Biblia, setările și fundalurile se păstrează în folderul de date al utilizatorului (nu în aplicație):
//   Linux ~/.local/share/Scriptora · Windows %APPDATA%/Scriptora · macOS ~/Library/Application Support/Scriptora
const { app, BrowserWindow, Menu, dialog, screen, shell } = require('electron');
const { spawn } = require('child_process');
const fs = require('fs');
const http = require('http');
const net = require('net');
const os = require('os');
const path = require('path');

const isWin = process.platform === 'win32';
let server = null, port = 0, panel = null, live = null, splash = null, quitting = false, restarting = false;

app.setName('Scriptora');
app.commandLine.appendSwitch('ozone-platform-hint', 'auto');                  // Wayland / X11 automat
app.commandLine.appendSwitch('autoplay-policy', 'no-user-gesture-required');  // fundaluri video
if (process.env.SCRIPTORA_NOGPU || process.env.BIBLESHOW_NOGPU) app.disableHardwareAcceleration();  // calculatoare foarte vechi

// ---------------------------------------------------------------- căi și configurare
function dataDir() {  // același folder pe care îl alege și serverul Python
  if (process.env.SCRIPTORA_DATA) return process.env.SCRIPTORA_DATA;
  const home = os.homedir();
  if (isWin) return path.join(process.env.APPDATA || path.join(home, 'AppData', 'Roaming'), 'Scriptora');
  if (process.platform === 'darwin') return path.join(home, 'Library', 'Application Support', 'Scriptora');
  return path.join(process.env.XDG_DATA_HOME || path.join(home, '.local', 'share'), 'Scriptora');
}
const userDir = () => app.getPath('userData');
const cfgFile = () => path.join(userDir(), 'config.json');
const logFile = () => path.join(userDir(), 'server.log');
const iconPath = () => { const p = path.join(__dirname, 'build', 'icon.png'); return fs.existsSync(p) ? p : undefined; };
const loadCfg = () => { try { return JSON.parse(fs.readFileSync(cfgFile(), 'utf8')); } catch (e) { return {}; } };
const saveCfg = c => { try { fs.mkdirSync(userDir(), { recursive: true }); fs.writeFileSync(cfgFile(), JSON.stringify(c, null, 1)); } catch (e) { /* ignorat */ } };
const url = p => `http://127.0.0.1:${port}${p}`;
const tail = f => { try { return fs.readFileSync(f, 'utf8').split('\n').slice(-12).join('\n'); } catch (e) { return ''; } };

function migrateLegacyConfig() {  // setările ferestrelor din versiunea veche (BibleShow) nu se pierd
  try {
    if (fs.existsSync(cfgFile())) return;
    const old = path.join(app.getPath('appData'), 'BibleShow', 'config.json');
    if (!fs.existsSync(old)) return;
    const c = JSON.parse(fs.readFileSync(old, 'utf8')); delete c.bible;  // Biblia se gestionează acum din aplicație
    saveCfg(c);
  } catch (e) { /* ignorat */ }
}

// ---------------------------------------------------------------- server local
const tryListen = p => new Promise((res, rej) => {
  const s = net.createServer(); s.once('error', rej);
  s.listen(p, '127.0.0.1', () => { const got = s.address().port; s.close(() => res(got)); });
});
async function pickPort(preferred) {  // portul fix păstrează datele din browser (program, istoric); altfel unul liber
  for (const p of [preferred, 0]) { try { return await tryListen(p); } catch (e) { /* ocupat */ } }
  throw new Error('Nu găsesc niciun port liber.');
}

function serverCommand() {
  const exe = isWin ? 'scriptora-server.exe' : 'scriptora-server';
  const bins = [path.join(__dirname, 'server', exe)];
  if (process.resourcesPath) bins.unshift(path.join(process.resourcesPath, exe));
  for (const b of bins) if (fs.existsSync(b)) return { cmds: [b], args: ['--no-tui'] };
  const py = path.join(__dirname, 'server', 'bibleshow.py');
  if (!fs.existsSync(py)) throw new Error('Nu găsesc serverul. Pune bibleshow.py în folderul server/ (vezi README).');
  const pys = process.env.PYTHON ? [process.env.PYTHON] : isWin ? ['py', 'python', 'python3'] : ['python3', 'python'];
  return { cmds: pys, args: [py, '--no-tui'] };
}

function spawnOne(cmd, args, env, log) {
  return new Promise((res, rej) => {
    const c = spawn(cmd, args, { env, cwd: dataDir(), windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'] });
    c.stdout.pipe(log, { end: false }); c.stderr.pipe(log, { end: false });
    c.once('error', rej); c.once('spawn', () => res(c));
  });
}

function waitReady(timeoutMs = 25000) {
  const end = Date.now() + timeoutMs;
  return new Promise((res, rej) => {
    const retry = () => (Date.now() > end ? rej(new Error('Serverul nu a pornit la timp.')) : setTimeout(tick, 200));
    const tick = () => {
      const req = http.get({ host: '127.0.0.1', port, path: '/api/info', timeout: 1000 }, r => { r.resume(); res(); });
      req.on('error', retry); req.on('timeout', () => { req.destroy(); retry(); });
    };
    tick();
  });
}

async function startServer() {
  const cfg = loadCfg();
  fs.mkdirSync(dataDir(), { recursive: true });
  port = await pickPort(cfg.port || 8000);
  const env = { ...process.env, PORT: String(port), SCRIPTORA_DATA: dataDir(), PYTHONUNBUFFERED: '1', PYTHONIOENCODING: 'utf-8' };
  delete env.BIBLE_FILE;      // Biblia se alege din aplicație (Setări → Biblie)
  delete env.BIBLESHOW_DATA;  // nume vechi
  fs.mkdirSync(userDir(), { recursive: true });  // la prima pornire folderul poate să nu existe încă
  const log = fs.createWriteStream(logFile(), { flags: 'w' });
  log.on('error', () => {});                      // un jurnal imposibil de scris nu trebuie să oprească aplicația
  const sc = serverCommand();
  let child = null, lastErr = null;
  for (const cmd of sc.cmds) { try { child = await spawnOne(cmd, sc.args, env, log); break; } catch (e) { lastErr = e; } }
  if (!child) throw new Error('Nu pot porni serverul (' + (lastErr && lastErr.message) + ').\nInstalează Python 3 + Flask sau folosește varianta împachetată (README).');
  server = child;
  let ready = false;
  const exited = new Promise((_, rej) => child.once('exit', code =>
    rej(new Error(`Serverul s-a oprit (cod ${code}).\n\n${tail(logFile())}`))));
  child.on('exit', () => {
    if (server === child) {
      server = null;
      if (ready && !quitting && !restarting) { dialog.showErrorBox('Scriptora', 'Serverul s-a oprit neașteptat.\n\n' + tail(logFile())); app.quit(); }
    }
  });
  await Promise.race([waitReady(), exited]);
  ready = true;
}

function stopServer() {
  return new Promise(res => {
    const c = server; if (!c) return res();
    server = null; c.once('exit', () => res());
    if (isWin) spawn('taskkill', ['/pid', String(c.pid), '/T', '/F'], { windowsHide: true }); else c.kill();
    setTimeout(res, 3000);
  });
}

async function restartServer() {
  restarting = true;
  try {
    await stopServer(); await startServer();
    if (panel) panel.loadURL(url('/'));
    if (live) live.loadURL(url('/live'));
  } catch (e) { dialog.showErrorBox('Scriptora', String(e.message || e)); } finally { restarting = false; }
}

// ---------------------------------------------------------------- ferestre
const webPrefs = { contextIsolation: true, nodeIntegration: false, sandbox: true, spellcheck: false };

function createSplash() {  // ecranul de pornire: apare imediat, cât timp pornește serverul
  splash = new BrowserWindow({ width: 460, height: 340, frame: false, resizable: false, center: true, show: false, skipTaskbar: true,
    alwaysOnTop: true, backgroundColor: '#0a1120', title: 'Scriptora', icon: iconPath(), webPreferences: webPrefs });
  splash.once('ready-to-show', () => { if (splash) splash.show(); });
  splash.loadFile(path.join(__dirname, 'splash.html'));
  splash.on('closed', () => { splash = null; });
}
const closeSplash = () => { if (splash) splash.close(); };

function createPanel() {
  panel = new BrowserWindow({ width: 1480, height: 900, minWidth: 360, minHeight: 500, backgroundColor: '#0a1120',
    title: 'Scriptora', icon: iconPath(), autoHideMenuBar: true, show: false, webPreferences: webPrefs });
  panel.once('ready-to-show', () => { panel.show(); setTimeout(closeSplash, 400); });
  panel.loadURL(url('/'));
  panel.webContents.setWindowOpenHandler(({ url: u }) => {      // butonul „⛶ /live” din panou
    if (/\/live(\?|$)/.test(u)) openLive();
    else if (/^https?:/.test(u)) shell.openExternal(u);
    return { action: 'deny' };
  });
  panel.on('closed', () => { panel = null; if (live) live.close(); });
}

function targetDisplay() {
  const cfg = loadCfg(), ds = screen.getAllDisplays();
  if (cfg.display === 0) return null;                            // fereastră normală
  const chosen = ds.find(d => d.id === cfg.display);
  if (chosen) return chosen;
  const primary = screen.getPrimaryDisplay();
  return ds.find(d => d.id !== primary.id) || null;              // automat: primul monitor extern
}

function openLive() {
  if (live) { live.focus(); return; }
  const d = targetDisplay();
  const opts = { backgroundColor: '#000000', title: 'Scriptora – Live', icon: iconPath(), autoHideMenuBar: true, show: false, webPreferences: webPrefs };
  if (d) Object.assign(opts, { x: d.bounds.x, y: d.bounds.y, width: d.bounds.width, height: d.bounds.height, frame: false });
  else Object.assign(opts, { width: 1280, height: 720 });
  live = new BrowserWindow(opts);
  live.setMenuBarVisibility(false);
  live.once('ready-to-show', () => { live.show(); if (d) live.setFullScreen(true); });
  live.loadURL(url('/live'));
  live.on('closed', () => { live = null; buildMenu(); });
  buildMenu();
}

function setDisplay(v) {
  const c = loadCfg(); if (v === undefined) delete c.display; else c.display = v; saveCfg(c);
  if (live) { live.once('closed', openLive); live.close(); } else buildMenu();
}

// ---------------------------------------------------------------- meniu și acțiuni
function openBible() {  // importul/schimbarea/eliminarea Bibliei se face în Setări → Biblie
  if (panel) { panel.show(); panel.focus(); panel.webContents.executeJavaScript('openBibleSettings()').catch(() => {}); }
}

function about() {
  dialog.showMessageBox(panel || undefined, { type: 'info', title: 'Scriptora', message: 'Scriptora ' + app.getVersion(),
    detail: `Electron ${process.versions.electron} · Chromium ${process.versions.chrome}\nDate: ${dataDir()}` });
}

function buildMenu() {
  const cfg = loadCfg(), ds = screen.getAllDisplays(), primary = screen.getPrimaryDisplay();
  const displayItems = [
    { label: 'Automat (monitor extern, dacă există)', type: 'radio', checked: cfg.display === undefined, click: () => setDisplay(undefined) },
    ...ds.map((d, i) => ({ label: `Ecran ${i + 1} — ${d.bounds.width}×${d.bounds.height}${d.id === primary.id ? ' (principal)' : ''}`,
      type: 'radio', checked: cfg.display === d.id, click: () => setDisplay(d.id) })),
    { label: 'Fereastră normală (fără ecran dedicat)', type: 'radio', checked: cfg.display === 0, click: () => setDisplay(0) }];
  const tpl = [
    ...(process.platform === 'darwin' ? [{ role: 'appMenu' }] : []),
    { label: 'Fișier', submenu: [
      { label: 'Biblie…', click: openBible },
      { label: 'Deschide folderul Bibliilor', click: () => shell.openPath(path.join(dataDir(), 'bibles')) },
      { label: 'Deschide folderul de date', click: () => shell.openPath(dataDir()) },
      { label: 'Repornește serverul', click: restartServer },
      { type: 'separator' }, { role: 'quit', label: 'Ieșire' }] },
    { label: 'Proiecție', submenu: [
      { label: live ? 'Închide proiecția' : 'Deschide proiecția', accelerator: 'CmdOrCtrl+L', click: () => (live ? live.close() : openLive()) },
      { label: 'Fullscreen proiecție', accelerator: 'F11', enabled: !!live, click: () => live && live.setFullScreen(!live.isFullScreen()) },
      { label: 'Ecran pentru proiecție', submenu: displayItems },
      { label: 'Deschide proiecția la pornire', type: 'checkbox', checked: cfg.autoLive !== false,
        click: m => { const c = loadCfg(); c.autoLive = m.checked; saveCfg(c); } }] },
    { label: 'Vizualizare', submenu: [
      { label: 'Reîncarcă panoul', accelerator: 'CmdOrCtrl+R', click: () => panel && panel.reload() },
      { role: 'zoomIn' }, { role: 'zoomOut' }, { role: 'resetZoom' },
      { role: 'toggleDevTools', label: 'Instrumente dezvoltator' }] },
    { label: 'Ajutor', submenu: [{ label: 'Jurnalul serverului', click: () => shell.openPath(logFile()) },
      { label: 'Jurnalul aplicației', click: () => shell.openPath(path.join(dataDir(), 'logs')) }, { label: 'Despre Scriptora', click: about }] }];
  Menu.setApplicationMenu(Menu.buildFromTemplate(tpl));
}

// ---------------------------------------------------------------- pornire / oprire
async function main() {
  migrateLegacyConfig();
  createSplash();
  buildMenu();
  screen.on('display-added', buildMenu); screen.on('display-removed', buildMenu);
  try { await startServer(); }
  catch (e) { closeSplash(); dialog.showErrorBox('Scriptora – serverul nu a pornit', String(e.message || e)); app.quit(); return; }
  createPanel();
  if (loadCfg().autoLive !== false) openLive();
}

if (!app.requestSingleInstanceLock()) { app.quit(); }
else {
  app.on('second-instance', () => { if (panel) { if (panel.isMinimized()) panel.restore(); panel.focus(); } });
  app.whenReady().then(main);
  app.on('window-all-closed', () => app.quit());
  app.on('before-quit', () => { quitting = true; stopServer(); });
}
