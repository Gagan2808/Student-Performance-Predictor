// Offline page: says whether the device or the server is offline, and reloads once the platform answers.
const state = document.getElementById("offline-state");
const title = document.querySelector("h1");
let checking = false;
async function check() {
  if (checking) return;
  if (!navigator.onLine) {
    title.textContent = "You're offline";
    state.textContent = "No internet connection";
    state.className = "badge badge-warn";
    return;
  }
  checking = true;
  try {
    const res = await fetch("/api/health", { cache: "no-store" });
    if (res.ok) {
      state.textContent = "Connected - opening the platform…";
      state.className = "badge badge-good";
      location.replace("/");
      return;
    }
    throw new Error(String(res.status));
  } catch {
    title.textContent = "Can't reach the platform";
    state.textContent = "Your internet works, but the server isn't answering. Retrying…";
    state.className = "badge badge-warn";
  } finally {
    checking = false;
  }
}
window.addEventListener("online", check);
window.addEventListener("offline", check);
check();
setInterval(check, 10000);
