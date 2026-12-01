"use strict";
const params = new URLSearchParams(location.search);
const input = document.getElementById("server");
const error = document.getElementById("error");
const button = document.getElementById("connect");
input.value = params.get("current") || "";
error.textContent = params.get("message") || "";
input.focus();
document.getElementById("form").addEventListener("submit", async (e) => {
  e.preventDefault();
  error.textContent = "";
  button.disabled = true;
  button.textContent = "Checking the address…";
  const result = await window.StudentPlatformDesktop.connect(input.value);
  if (!result.ok) {
    error.textContent = result.error;
    button.disabled = false;
    button.textContent = "Connect";
  }
});
