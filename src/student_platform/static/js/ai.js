// AI Brain page (add-on). Loaded only when a student opens #/ai, so the rest of the website is unchanged.
// Every message is inserted as text (never HTML). The AI has no tools: it can only answer.

const STARTERS = [
  "Make me a study plan for this week",
  "Mera score kaise improve karu?",
  "प्रकाश संश्लेषण (photosynthesis) आसान भाषा में समझाओ",
  "Explain Pythagoras' theorem with an example",
];
const LANGUAGE_CHOICES = [
  ["auto", "Same as my message (automatic)"], ["en", "English"], ["hi", "हिन्दी (Hindi)"], ["hinglish", "Hinglish"],
];

// The current chat stays here while the app is open (also when memory is off, so nothing is stored on the server).
const session = { conversationId: null, messages: [] };

function loadStyles() {
  if (document.getElementById("ai-css")) return;
  const link = document.createElement("link");
  link.id = "ai-css";
  link.rel = "stylesheet";
  link.href = new URL("../css/ai.css", import.meta.url).href;  // same versioned folder as this script
  document.head.append(link);
}

export async function viewAI({ h, api, toast, page, setBusy, state, isLocal }) {
  loadStyles();
  const head = page("AI Brain", "Your personal study assistant. Ask in English, हिन्दी or Hinglish.");
  if (isLocal) {
    return h("div", {}, head, h("section", { class: "card ai-setup" },
      h("h2", {}, "Needs a school server"),
      h("p", {}, "The AI Brain runs on your school's Student Platform server, not inside the app on this phone. "
        + "Connect the app to your school's server (My profile → Connect to a school server) to use it.")));
  }

  const [status, prefs] = await Promise.all([api("GET", "/api/ai/status"), api("GET", "/api/ai/settings")]);
  const isAdmin = state.user.role === "admin";
  const root = h("div", { class: "ai-page" }, head);

  // ------------------------------------------------------------------ connection status
  const statusBox = h("div", { class: "ai-status", role: "status" });
  function renderStatus(s) {
    if (s.available) {
      statusBox.replaceChildren(
        h("span", { class: "badge badge-good" }, "Connected"),
        h("span", {}, ` ${s.provider_label}${s.model ? ` · ${s.model}` : ""}`),
        s.offline_capable ? h("span", { class: "badge badge-neutral" }, "Works offline") : null);
    } else {
      statusBox.replaceChildren(h("span", { class: "badge badge-warn" }, "Not set up"),
        h("span", {}, " No AI model is connected yet."));
    }
  }
  renderStatus(status);
  root.append(statusBox);

  if (!status.available) {
    const recheck = h("button", { class: "btn btn-secondary", type: "button" }, "Check again");
    recheck.addEventListener("click", async () => {
      setBusy(recheck, true, "Checking…");
      try {
        const s = await api("GET", `/api/ai/status${isAdmin ? "?refresh=true" : ""}`);
        if (s.available) { toast("AI model connected."); location.reload(); return; }
        toast("Still no AI model connected.", true);
      } catch (e) { toast(e.message, true); }
      setBusy(recheck, false);
    });
    root.append(h("section", { class: "card ai-setup" },
      h("h2", {}, "The AI Brain isn't set up yet"),
      h("p", {}, "It needs a real AI model. It never shows made-up answers, so the chat stays off until one is connected."),
      h("ul", {}, ...status.setup_help.map((line) => h("li", {}, line))),
      isAdmin && status.providers.length ? h("div", { class: "ai-providers" }, h("h3", {}, "What was checked"),
        h("ul", {}, ...status.providers.map((p) => h("li", {}, h("strong", {}, p.label), `: ${p.detail}`)))) : null,
      isAdmin ? h("p", { class: "muted" }, "Full instructions: docs/AI_BRAIN.md in the project.") : null,
      recheck));
    return root;
  }

  // ------------------------------------------------------------------ layout
  const log = h("div", { class: "ai-log", role: "log", "aria-live": "polite", "aria-label": "Conversation" });
  const input = h("textarea", { id: "ai-input", rows: "3", maxlength: "4000",
    placeholder: "Type your question… (Enter to send, Shift+Enter for a new line)", "aria-label": "Your message" });
  const send = h("button", { class: "btn btn-primary", type: "submit" }, "Send");
  const savedNote = h("p", { class: "muted ai-saved-note" });
  const form = h("form", { class: "ai-composer" }, input, h("div", { class: "ai-composer-row" }, savedNote, send));
  const convList = h("ul", { class: "ai-conversations" });
  const memoryList = h("ul", { class: "ai-memories" });

  function updateSavedNote() {
    savedNote.textContent = prefs.memory_enabled
      ? "Remember me is on: this chat is saved to your account."
      : "Remember me is off: this chat isn't saved and is gone when you close the app.";
  }

  function bubble(m) {
    const meta = m.role === "assistant" && m.provider
      ? h("div", { class: "ai-meta" }, m.provider === "ollama" ? "Local model" : "Claude") : null;
    return h("div", { class: `ai-msg ai-${m.role}` },
      h("div", { class: "ai-who" }, m.role === "user" ? "You" : "AI Brain"),
      h("div", { class: "ai-text" }, m.content),
      ...(m.notices || []).map((n) => h("div", { class: "ai-notice" }, n)), meta);
  }

  function renderLog() {
    if (!session.messages.length) {
      log.replaceChildren(h("div", { class: "ai-empty" },
        h("p", {}, `Hi ${state.user.full_name.split(" ")[0]}! Ask me anything: homework, concepts, a study plan, or how to improve your score.`),
        h("div", { class: "ai-starters" }, ...STARTERS.map((text) => h("button", {
          class: "btn btn-secondary btn-sm", type: "button", onclick: () => { input.value = text; input.focus(); },
        }, text)))));
      return;
    }
    log.replaceChildren(...session.messages.map(bubble));
    log.scrollTop = log.scrollHeight;
  }

  async function sendMessage(text) {
    const history = session.messages.filter((m) => !m.command && !m.error).slice(-20)
      .map((m) => ({ role: m.role, content: m.content }));
    session.messages.push({ role: "user", content: text });
    renderLog();
    const thinking = h("div", { class: "ai-msg ai-assistant ai-thinking" }, h("div", { class: "ai-who" }, "AI Brain"),
      h("div", { class: "ai-text" }, "Thinking…"));
    log.append(thinking);
    log.scrollTop = log.scrollHeight;
    setBusy(send, true, "Sending…");
    input.disabled = true;
    try {
      const res = await api("POST", "/api/ai/chat", {
        message: text, conversation_id: session.conversationId, history: prefs.memory_enabled ? [] : history });
      session.messages.push({ role: "assistant", content: res.reply, provider: res.provider, notices: res.notices,
        command: res.command });
      if (res.command) session.messages[session.messages.length - 2].command = true;
      if (res.conversation_id) session.conversationId = res.conversation_id;
      if (res.saved) loadConversations();
      if (res.command) loadMemories();
    } catch (e) {
      session.messages.pop();  // let the student send it again
      input.value = text;
      session.messages.push({ role: "assistant", content: e.message, error: true, notices: [] });
      toast(e.message, true);
    } finally {
      setBusy(send, false);
      input.disabled = false;
      renderLog();
      input.focus();
    }
  }

  form.addEventListener("submit", (ev) => {
    ev.preventDefault();
    const text = input.value.trim();
    if (!text || send.disabled) return;
    input.value = "";
    sendMessage(text);
  });
  input.addEventListener("keydown", (ev) => {
    if (ev.key === "Enter" && !ev.shiftKey && !ev.isComposing) { ev.preventDefault(); form.requestSubmit(); }
  });

  // ------------------------------------------------------------------ saved conversations
  async function loadConversations() {
    if (!prefs.memory_enabled) {
      convList.replaceChildren(h("li", { class: "muted" }, "Turn on Remember me to keep your chats."));
      return;
    }
    try {
      const data = await api("GET", "/api/ai/conversations");
      if (!data.items.length) { convList.replaceChildren(h("li", { class: "muted" }, "No saved chats yet.")); return; }
      convList.replaceChildren(...data.items.map((c) => {
        const open = h("button", { class: "linklike ai-conv-title", type: "button",
          "aria-current": c.id === session.conversationId ? "true" : false }, c.title || "Untitled chat");
        open.addEventListener("click", async () => {
          try {
            const full = await api("GET", `/api/ai/conversations/${c.id}`);
            session.conversationId = full.id;
            session.messages = full.messages.map((m) => ({ role: m.role, content: m.content, provider: m.provider }));
            renderLog();
            loadConversations();
            input.focus();
          } catch (e) { toast(e.message, true); }
        });
        const del = h("button", { class: "btn btn-ghost btn-sm", type: "button", "aria-label": `Delete chat: ${c.title}` }, "Delete");
        del.addEventListener("click", async () => {
          if (!confirm("Delete this chat?")) return;
          try {
            await api("DELETE", `/api/ai/conversations/${c.id}`);
            if (session.conversationId === c.id) { session.conversationId = null; session.messages = []; renderLog(); }
            toast("Chat deleted.");
            loadConversations();
          } catch (e) { toast(e.message, true); }
        });
        return h("li", {}, open, del);
      }));
    } catch (e) { convList.replaceChildren(h("li", { class: "form-error" }, e.message)); }
  }

  // ------------------------------------------------------------------ memory notes
  const memoryForm = h("form", { class: "ai-memory-form" });
  const memoryKind = h("select", { "aria-label": "Type of note" },
    h("option", { value: "preference" }, "Preference"), h("option", { value: "instruction" }, "Instruction"),
    h("option", { value: "note" }, "About me"));
  const memoryText = h("input", { type: "text", maxlength: "500", "aria-label": "What should the AI Brain remember?",
    placeholder: "e.g. I'm in class 10 and find algebra hard" });
  const memoryAdd = h("button", { class: "btn btn-secondary btn-sm", type: "submit" }, "Remember");
  memoryForm.append(memoryKind, memoryText, memoryAdd);
  memoryForm.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    if (!memoryText.value.trim()) return;
    try {
      await api("POST", "/api/ai/memories", { kind: memoryKind.value, content: memoryText.value });
      memoryText.value = "";
      toast("Saved to memory.");
      loadMemories();
    } catch (e) { toast(e.message, true); }
  });

  async function loadMemories() {
    memoryForm.hidden = !prefs.memory_enabled;
    if (!prefs.memory_enabled) {
      memoryList.replaceChildren(h("li", { class: "muted" }, "Memory is off. Nothing about you is remembered."));
      return;
    }
    try {
      const data = await api("GET", "/api/ai/memories");
      if (!data.items.length) {
        memoryList.replaceChildren(h("li", { class: "muted" }, "Nothing saved yet. Add a note below, or type /remember … in the chat."));
        return;
      }
      const kinds = { preference: "Preference", instruction: "Instruction", note: "About me" };
      memoryList.replaceChildren(...data.items.map((m) => {
        const del = h("button", { class: "btn btn-ghost btn-sm", type: "button", "aria-label": `Forget: ${m.content}` }, "Forget");
        del.addEventListener("click", async () => {
          try { await api("DELETE", `/api/ai/memories/${m.id}`); toast("Forgotten."); loadMemories(); }
          catch (e) { toast(e.message, true); }
        });
        return h("li", {}, h("span", { class: "badge badge-neutral" }, kinds[m.kind] || m.kind), " ", m.content, del);
      }));
    } catch (e) { memoryList.replaceChildren(h("li", { class: "form-error" }, e.message)); }
  }

  // ------------------------------------------------------------------ settings
  const memoryToggle = h("input", { type: "checkbox", id: "ai-memory", checked: prefs.memory_enabled });
  const shareToggle = h("input", { type: "checkbox", id: "ai-share", checked: prefs.share_predictions });
  const languageSelect = h("select", { id: "ai-language" },
    ...LANGUAGE_CHOICES.map(([v, label]) => h("option", { value: v, selected: prefs.language === v }, label)));

  async function savePrefs(change) {
    try {
      Object.assign(prefs, await api("PUT", "/api/ai/settings", change));
      updateSavedNote();
      loadConversations();
      loadMemories();
      toast("AI Brain settings saved.");
    } catch (e) { toast(e.message, true); }
    memoryToggle.checked = prefs.memory_enabled;
    shareToggle.checked = prefs.share_predictions;
    languageSelect.value = prefs.language;
  }
  memoryToggle.addEventListener("change", () => {
    if (!memoryToggle.checked && !confirm("Turn off Remember me? New chats won't be saved and your notes won't be used. "
      + "Anything already saved stays until you delete it.")) { memoryToggle.checked = true; return; }
    session.conversationId = null;
    savePrefs({ memory_enabled: memoryToggle.checked });
  });
  shareToggle.addEventListener("change", () => savePrefs({ share_predictions: shareToggle.checked }));
  languageSelect.addEventListener("change", () => savePrefs({ language: languageSelect.value }));

  const wipe = h("button", { class: "btn btn-secondary btn-sm", type: "button" }, "Delete all my AI Brain data");
  wipe.addEventListener("click", async () => {
    if (!confirm("Delete all your AI Brain chats, notes and settings? Your account, predictions and everything else stay as they are.")) return;
    try {
      await api("DELETE", "/api/ai/data");
      Object.assign(prefs, { memory_enabled: false, share_predictions: false, language: "auto" });
      session.conversationId = null;
      session.messages = [];
      memoryToggle.checked = false; shareToggle.checked = false; languageSelect.value = "auto";
      updateSavedNote(); renderLog(); loadConversations(); loadMemories();
      toast("All AI Brain data deleted.");
    } catch (e) { toast(e.message, true); }
  });

  const newChat = h("button", { class: "btn btn-primary btn-block", type: "button" }, "New chat");
  newChat.addEventListener("click", () => { session.conversationId = null; session.messages = []; renderLog(); loadConversations(); input.focus(); });

  const side = h("aside", { class: "ai-side" },
    newChat,
    h("section", { class: "card" }, h("h2", {}, "Saved chats"), convList),
    h("section", { class: "card" }, h("h2", {}, "Settings"),
      h("div", { class: "checkbox" }, memoryToggle, h("label", { for: "ai-memory" }, "Remember me (save chats and notes)")),
      h("div", { class: "checkbox" }, shareToggle, h("label", { for: "ai-share" }, "Let the AI see my latest prediction for personal advice")),
      h("p", { class: "hint muted" }, `Your messages are answered by ${status.provider === "ollama" ? "a model on your school's server" : "Claude, a cloud AI service by Anthropic"}.`),
      h("div", { class: "field" }, h("label", { for: "ai-language" }, "Reply language"), languageSelect),
      wipe),
    h("section", { class: "card" }, h("h2", {}, "Memory"), memoryList, memoryForm));

  root.append(h("div", { class: "ai-layout" }, h("section", { class: "card ai-chat" }, log, form), side));
  updateSavedNote();
  renderLog();
  loadConversations();
  loadMemories();
  return root;
}
