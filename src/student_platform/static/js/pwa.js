// Progressive Web App support: install prompt, service worker updates, connection status,
// device detection, and bridges to the Android / Windows app shells.

// Compatibility for older Android WebViews (Chromium 80-85, e.g. Android 8-11 phones that haven't
// updated "Android System WebView"). This module is imported before any page code runs.
for (const proto of [Element.prototype, DocumentFragment.prototype, Document.prototype]) {
  if (!proto.replaceChildren) {
    proto.replaceChildren = function replaceChildren(...nodes) {
      while (this.lastChild) this.removeChild(this.lastChild);
      this.append(...nodes);
    };
  }
}

const UA = navigator.userAgent || "";

/** Running inside our Android or Windows app? (they add "StudentPlatformApp/<platform>/<version>") */
export function nativeApp() {
  const m = UA.match(/StudentPlatformApp\/(android|windows|macos)\/([\d.]+)/);
  return m ? { platform: m[1], version: m[2] } : null;
}

export function isStandalone() {
  return window.matchMedia("(display-mode: standalone)").matches || window.navigator.standalone === true;
}

/** Best guess of the visitor's device, for the download page. */
export function detectDevice() {
  const iPadOS = navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1;
  let os = "other";
  if (/Android/i.test(UA)) os = "android";
  else if (/iPhone|iPod/i.test(UA)) os = "iphone";
  else if (/iPad/i.test(UA) || iPadOS) os = "ipad";
  else if (/Windows NT/i.test(UA)) os = "windows";
  else if (/CrOS/i.test(UA)) os = "chromeos";
  else if (/Macintosh|Mac OS X/i.test(UA)) os = "macos";
  else if (/Linux/i.test(UA)) os = "linux";
  const browser = /Edg\//.test(UA) ? "Edge" : /SamsungBrowser/.test(UA) ? "Samsung Internet" : /Firefox\//.test(UA) ? "Firefox"
    : /CriOS|Chrome\//.test(UA) ? "Chrome" : /Safari\//.test(UA) ? "Safari" : "your browser";
  const labels = { android: "Android phone or tablet", iphone: "iPhone", ipad: "iPad", windows: "Windows PC", macos: "Mac",
    chromeos: "Chromebook", linux: "Linux computer", other: "device" };
  return { os, browser, label: labels[os] };
}

// ---- install prompt ----------------------------------------------------------------------
let deferredPrompt = null;
const installListeners = new Set();
window.addEventListener("beforeinstallprompt", (e) => {
  e.preventDefault();  // show our own "Install app" button instead of the browser's mini-bar
  deferredPrompt = e;
  installListeners.forEach((fn) => fn());
});
window.addEventListener("appinstalled", () => { deferredPrompt = null; installListeners.forEach((fn) => fn()); });

export const canPromptInstall = () => deferredPrompt !== null;
export function onInstallChange(fn) { installListeners.add(fn); return () => installListeners.delete(fn); }
export async function promptInstall() {
  if (!deferredPrompt) return "unavailable";
  deferredPrompt.prompt();
  const { outcome } = await deferredPrompt.userChoice;
  deferredPrompt = null;
  installListeners.forEach((fn) => fn());
  return outcome;  // "accepted" | "dismissed"
}

// ---- service worker + update notification ----------------------------------------------------
let swRegistration = null;
let updateRequested = false;  // set when the student presses "Update now"
export const serviceWorker = () => swRegistration;

function showUpdateBar(worker) {
  if (document.getElementById("update-bar")) return;
  const bar = document.createElement("div");
  bar.id = "update-bar";
  bar.className = "update-bar";
  bar.setAttribute("role", "status");
  const text = document.createElement("span");
  text.textContent = "A new version of the Student Platform is ready.";
  const go = document.createElement("button");
  go.className = "btn";
  go.type = "button";
  go.textContent = "Update now";
  go.addEventListener("click", () => {
    go.disabled = true;
    updateRequested = true;
    worker.postMessage({ type: "SKIP_WAITING" });
  });
  const later = document.createElement("button");
  later.className = "btn";
  later.type = "button";
  later.textContent = "Later";
  later.addEventListener("click", () => bar.remove());
  bar.append(text, go, later);
  document.querySelector(".topbar").after(bar);
}

const onPhoneMode = () => Boolean(window.StudentPlatformNative && window.StudentPlatformNative.isLocal && window.StudentPlatformNative.isLocal());

export async function registerServiceWorker() {
  // The Android app's on-phone mode already has every file inside the app; no caching worker is needed.
  if (!("serviceWorker" in navigator) || !window.isSecureContext || onPhoneMode()) return null;
  try {
    swRegistration = await navigator.serviceWorker.register("/sw.js", { scope: "/" });
  } catch {
    return null;  // the site still works without it
  }
  const hadController = Boolean(navigator.serviceWorker.controller);
  if (swRegistration.waiting && hadController) showUpdateBar(swRegistration.waiting);
  swRegistration.addEventListener("updatefound", () => {
    const worker = swRegistration.installing;
    worker?.addEventListener("statechange", () => {
      if (worker.state === "installed" && navigator.serviceWorker.controller) showUpdateBar(worker);
    });
  });
  let reloading = false;
  navigator.serviceWorker.addEventListener("controllerchange", () => {
    // Reload only when the student chose to update (never swap the page under them otherwise).
    if (updateRequested && !reloading) { reloading = true; location.reload(); }
  });
  const check = () => swRegistration.update().catch(() => {});
  document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible") check(); });
  setInterval(check, 30 * 60 * 1000);
  return swRegistration;
}

// ---- connection status indicator ------------------------------------------------------------
export function watchConnection() {
  if (onPhoneMode()) return;  // works without internet
  let box = null, timer = 0;
  const show = (text, ok) => {
    clearTimeout(timer);
    if (!box) {
      box = document.createElement("div");
      box.className = "net-status";
      box.setAttribute("role", "status");
      document.body.append(box);
    }
    box.textContent = text;
    box.classList.toggle("ok", ok);
    if (ok) timer = setTimeout(() => { box?.remove(); box = null; }, 3000);
  };
  window.addEventListener("offline", () => show("You're offline. Changes can't be saved until you reconnect.", false));
  window.addEventListener("online", () => show("Back online", true));
  if (!navigator.onLine) show("You're offline. Changes can't be saved until you reconnect.", false);
}

// ---- notifications & files across browser / Android app / Windows app -----------------------
const android = () => window.StudentPlatformNative;

export function notificationPermission() {
  if (android()) return android().notificationPermission();  // "granted" | "denied" | "default"
  return "Notification" in window ? Notification.permission : "unsupported";
}

export async function requestNotificationPermission() {
  if (android()) { android().requestNotificationPermission(); return "requested"; }
  if (!("Notification" in window)) return "unsupported";
  return Notification.requestPermission();
}

/** Show a system notification (only called for messages the student hasn't seen yet). */
export async function systemNotify(title, body, link = "#/notifications") {
  if (android()) { android().notify(title, body); return; }
  if (!("Notification" in window) || Notification.permission !== "granted") return;
  const options = { body, icon: "/static/icons/icon-192.png", badge: "/static/icons/icon-192.png", data: { link } };
  try {
    if (swRegistration) await swRegistration.showNotification(title, options);
    else new Notification(title, options);
  } catch { /* some browsers only allow it from a service worker */ }
}

/** Save a generated file. The Android app can't download blob: links, so it gets the bytes directly. */
export async function saveBlob(blob, filename) {
  if (android()) {
    const buf = new Uint8Array(await blob.arrayBuffer());
    let bin = "";
    for (let i = 0; i < buf.length; i += 0x8000) bin += String.fromCharCode(...buf.subarray(i, i + 0x8000));
    android().saveFile(filename, blob.type || "application/octet-stream", btoa(bin));
    return "saved";
  }
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 60000);
  return "downloaded";
}
