// Student Platform desktop app (Windows). The school's own Student Platform in an app window:
// one shared backend for website, Android, Windows and browser-installed versions.
"use strict";
const { app, BrowserWindow, Menu, shell, dialog, session, net, ipcMain } = require("electron");
const path = require("node:path");
const fs = require("node:fs");

const APP_ID = "io.github.gagan2808.studentplatform";
const PLATFORM_LABEL = process.platform === "darwin" ? "macos" : "windows";
const UA_SUFFIX = ` StudentPlatformApp/${PLATFORM_LABEL}/${app.getVersion()}`;
let win = null;
let server = null;

// ---- settings ---------------------------------------------------------------------------------
const configFile = () => path.join(app.getPath("userData"), "config.json");
function bundledDefault() {
  try { return JSON.parse(fs.readFileSync(path.join(__dirname, "app-config.json"), "utf8")).defaultServerUrl || ""; }
  catch { return ""; }
}
function loadServer() {
  try { return JSON.parse(fs.readFileSync(configFile(), "utf8")).serverUrl || null; } catch { return bundledDefault() || null; }
}
function saveServer(url) {
  fs.mkdirSync(app.getPath("userData"), { recursive: true });
  fs.writeFileSync(configFile(), JSON.stringify({ serverUrl: url }, null, 2));
}
function log(...parts) {
  try {
    const dir = path.join(app.getPath("userData"), "logs");
    fs.mkdirSync(dir, { recursive: true });
    fs.appendFileSync(path.join(dir, "main.log"), `${new Date().toISOString()} ${parts.join(" ")}\n`);
  } catch { /* logging must never crash the app */ }
}

const PRIVATE_HOST = /^(localhost|127\.\d+\.\d+\.\d+|10\.\d+\.\d+\.\d+|192\.168\.\d+\.\d+|172\.(1[6-9]|2\d|3[01])\.\d+\.\d+)$/;
/** Clean origin like https://students.school.org; plain http only for this computer or the school's own network. */
function normalize(input) {
  let text = String(input || "").trim().replace(/\/+$/, "");
  if (!text) throw new Error("Enter your school's platform address.");
  if (!/^https?:\/\//i.test(text)) text = `https://${text}`;
  let u;
  try { u = new URL(text); } catch { throw new Error("That doesn't look like a web address."); }
  if (u.protocol === "http:" && !PRIVATE_HOST.test(u.hostname)) {
    throw new Error("For your security the app only connects over https:// (http is allowed only on the school network).");
  }
  return u.origin;
}
async function verify(origin) {
  let res;
  try { res = await net.fetch(`${origin}/api/health`, { cache: "no-store" }); }
  catch { throw new Error("Couldn't connect. Check the address and your internet connection."); }
  let body = null;
  try { body = await res.json(); } catch { /* not JSON */ }
  if (!body || !("version" in body)) throw new Error("This address isn't a Student Platform server.");
  if (!res.ok) throw new Error("The platform is having a problem right now. Try again in a few minutes.");
}
const trusted = (url) => Boolean(server) && (url === server || url.startsWith(`${server}/`));
const isLocalPage = (url) => url.startsWith("file://");

// ---- window -------------------------------------------------------------------------------------
function showSetup(message) {
  win.loadFile(path.join(__dirname, "pages", "setup.html"), { query: { current: server || bundledDefault() || "", message: message || "" } });
}
function showOffline() {
  win.loadFile(path.join(__dirname, "pages", "offline.html"), { query: { server: server || "" } });
}
function openPlatform(hash = "") {
  win.loadURL(`${server}/${hash}`).catch(() => { /* did-fail-load shows the offline page */ });
}

function createWindow() {
  win = new BrowserWindow({
    width: 1240, height: 840, minWidth: 380, minHeight: 500, show: false, title: "Student Platform",
    backgroundColor: "#f6f7f9", icon: path.join(__dirname, "build", "icon.png"), autoHideMenuBar: true,
    webPreferences: { preload: path.join(__dirname, "preload.js"), contextIsolation: true, sandbox: true,
                      nodeIntegration: false, webviewTag: false, spellcheck: true },
  });
  win.webContents.setUserAgent(win.webContents.getUserAgent() + UA_SUFFIX);
  win.once("ready-to-show", () => win.show());

  // Stay on the school's platform; everything else opens in the normal browser.
  win.webContents.on("will-navigate", (event, url) => {
    if (trusted(url) || isLocalPage(url)) return;
    event.preventDefault();
    if (/^https?:\/\//.test(url)) shell.openExternal(url);
  });
  win.webContents.setWindowOpenHandler(({ url }) => {
    if (/^https?:\/\//.test(url)) shell.openExternal(url);
    return { action: "deny" };
  });
  win.webContents.on("did-fail-load", (_e, code, desc, url, isMainFrame) => {
    if (!isMainFrame || code === -3 /* aborted by a new navigation */ || isLocalPage(url)) return;
    log("load failed", code, desc, url);
    showOffline();
  });
  win.webContents.on("render-process-gone", (_e, details) => { log("renderer gone", details.reason); showOffline(); });

  if (server) openPlatform(); else showSetup();
}

// Only the platform may show notifications; every other permission (camera, location, …) is refused.
function lockPermissions() {
  session.defaultSession.setPermissionRequestHandler((_wc, permission, callback, details) =>
    callback(permission === "notifications" && trusted(details.requestingUrl || "")));
  session.defaultSession.setPermissionCheckHandler((_wc, permission, origin) =>
    permission === "notifications" && trusted(origin || ""));
}

// ---- IPC (from the setup/offline pages and the platform) ----------------------------------------
function senderAllowed(event) {
  const url = event.senderFrame?.url || "";
  return isLocalPage(url) || trusted(url);
}
ipcMain.handle("app:info", (event) => senderAllowed(event)
  ? { version: app.getVersion(), platform: PLATFORM_LABEL, server } : null);
ipcMain.handle("app:connect", async (event, input) => {
  if (!senderAllowed(event)) return { ok: false, error: "Not allowed." };
  try {
    const origin = normalize(input);
    await verify(origin);
    server = origin;
    saveServer(origin);
    log("server set", origin);
    openPlatform();
    scheduleUpdateChecks();
    return { ok: true };
  } catch (err) { return { ok: false, error: err.message }; }
});
ipcMain.handle("app:retry", (event) => { if (senderAllowed(event) && server) openPlatform(); });
ipcMain.handle("app:change-server", (event) => { if (senderAllowed(event)) showSetup(); });
ipcMain.handle("app:check-updates", (event) => senderAllowed(event) ? checkForUpdates(true) : null);

// ---- updates (electron-updater, fed by the platform's own update feed) ---------------------------
let updater = null;
function getUpdater() {
  if (updater) return updater;
  ({ autoUpdater: updater } = require("electron-updater"));
  updater.autoDownload = false;          // never download without asking
  updater.autoInstallOnAppQuit = false;  // never install without asking
  updater.logger = { info: (m) => log("updater", m), warn: (m) => log("updater WARN", m), error: (m) => log("updater ERROR", m), debug: () => {} };
  updater.on("update-available", async (info) => {
    const { response } = await dialog.showMessageBox(win, {
      type: "info", buttons: ["Download now", "Later"], defaultId: 0, cancelId: 1, title: "Update available",
      message: `Student Platform ${info.version} is available`,
      detail: `You have version ${app.getVersion()}. The download is checked (SHA-512) before it is installed.`,
    });
    if (response === 0) updater.downloadUpdate().catch((e) => log("download failed", e.message));
  });
  updater.on("download-progress", (p) => win?.setProgressBar(p.percent / 100));
  updater.on("update-downloaded", async (info) => {
    win?.setProgressBar(-1);
    const { response } = await dialog.showMessageBox(win, {
      type: "info", buttons: ["Restart and install", "Later"], defaultId: 0, cancelId: 1, title: "Update ready",
      message: `Version ${info.version} is ready to install`, detail: "The app will close, update and open again.",
    });
    if (response === 0) updater.quitAndInstall(false, true);
  });
  return updater;
}
async function checkForUpdates(manual = false) {
  if (!server) return { status: "no-server" };
  if (!app.isPackaged || process.platform !== "win32") {
    if (manual) dialog.showMessageBox(win, { message: "Automatic updates work in the installed Windows app." });
    return { status: "unsupported" };
  }
  const u = getUpdater();
  u.setFeedURL({ provider: "generic", url: `${server}/api/apps/update/windows` });
  try {
    const result = await u.checkForUpdates();
    const latest = result?.updateInfo?.version;
    if (manual && (!latest || latest === app.getVersion())) {
      dialog.showMessageBox(win, { message: `You have the latest version (${app.getVersion()}).` });
    }
    return { status: "checked", latest };
  } catch (err) {
    log("update check failed", err.message);
    if (manual) dialog.showMessageBox(win, { type: "warning", message: "Couldn't check for updates right now.", detail: err.message });
    return { status: "error" };
  }
}
let updateTimer = null;
function scheduleUpdateChecks() {
  clearInterval(updateTimer);
  setTimeout(() => checkForUpdates(false), 8000);
  updateTimer = setInterval(() => checkForUpdates(false), 6 * 60 * 60 * 1000);
}

// ---- menu ---------------------------------------------------------------------------------------
function buildMenu() {
  const template = [
    { label: "&File", submenu: [
      { label: "Change server address…", click: () => showSetup() },
      { type: "separator" }, { role: "quit" } ] },
    { label: "&View", submenu: [
      { label: "Home", accelerator: "Alt+Home", click: () => server && openPlatform() },
      { role: "reload" }, { type: "separator" }, { role: "resetZoom" }, { role: "zoomIn" }, { role: "zoomOut" },
      { type: "separator" }, { role: "togglefullscreen" }, ...(app.isPackaged ? [] : [{ role: "toggleDevTools" }]) ] },
    { label: "&Help", submenu: [
      { label: "Check for updates…", click: () => checkForUpdates(true) },
      { label: "Open in browser", click: () => server && shell.openExternal(server) },
      { type: "separator" },
      { label: "About Student Platform", click: () => dialog.showMessageBox(win, {
        title: "About", message: `Student Platform ${app.getVersion()}`,
        detail: `Connected to: ${server || "not set up yet"}\nApp data: ${app.getPath("userData")}` }) } ] },
  ];
  Menu.setApplicationMenu(Menu.buildFromTemplate(template));
}

// ---- start --------------------------------------------------------------------------------------
if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on("second-instance", () => { if (win) { if (win.isMinimized()) win.restore(); win.focus(); } });
  app.setAppUserModelId(APP_ID);  // Windows: needed for notifications and taskbar grouping
  app.whenReady().then(() => {
    server = loadServer();
    lockPermissions();
    buildMenu();
    createWindow();
    if (server) scheduleUpdateChecks();
    log("started", app.getVersion(), server || "(no server)");
  });
  app.on("window-all-closed", () => app.quit());
  process.on("uncaughtException", (err) => log("uncaught", err.stack || err.message));
}
