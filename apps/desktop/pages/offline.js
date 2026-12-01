"use strict";
const server = new URLSearchParams(location.search).get("server") || "";
document.getElementById("server").textContent = server ? `Server: ${server}` : "";
const api = window.StudentPlatformDesktop;
const setState = () => {
  document.getElementById("title").textContent = navigator.onLine ? "Can't reach the platform" : "You're offline";
};
setState();
window.addEventListener("online", () => { setState(); api.retry(); });
window.addEventListener("offline", setState);
document.getElementById("retry").addEventListener("click", () => api.retry());
document.getElementById("change").addEventListener("click", () => api.changeServer());
setInterval(() => { if (navigator.onLine) api.retry(); }, 30000);
