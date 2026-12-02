// The only bridge between web pages and the app. No Node.js access is given to any page;
// the main process also checks which page is calling before acting.
"use strict";
const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("StudentPlatformDesktop", {
  info: () => ipcRenderer.invoke("app:info"),
  connect: (address) => ipcRenderer.invoke("app:connect", String(address || "")),
  retry: () => ipcRenderer.invoke("app:retry"),
  changeServer: () => ipcRenderer.invoke("app:change-server"),
  checkForUpdates: () => ipcRenderer.invoke("app:check-updates"),
});
