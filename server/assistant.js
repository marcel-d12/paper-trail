// The question box: the auditor asks the assistant from the page he is on, the answer appears here.
// Shared by the cockpit and the case files. It only talks to this server (/api/ask, /api/assistant), which appends
// the question to a file; the assistant in the terminal answers into another file. An answer is an explanation,
// never evidence, and a question typed here never sends a request or an accusation.
(function () {
  "use strict";
  if (window.ptAssistant || !window.PT_SESSION || window.PT_SESSION.indexOf("__") === 0) return;
  const OFF_KEY = "pt-assistant-off";
  const read = (k) => { try { return localStorage.getItem(k); } catch (e) { return null; } };
  const write = (k, v) => { try { v == null ? localStorage.removeItem(k) : localStorage.setItem(k, v); } catch (e) { /* private window */ } };
  const esc = (v) => String(v == null ? "" : v).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  // An answer is plain text with a little structure: paragraphs, "- " lists, **bold** and `code`. Nothing else is interpreted.
  function rich(text) {
    const inline = (s) => esc(s).replace(/\*\*([^*]+)\*\*/g, "<b>$1</b>").replace(/`([^`]+)`/g, "<code>$1</code>");
    const out = []; let list = [];
    const flush = () => { if (list.length) { out.push("<ul>" + list.map((l) => "<li>" + inline(l) + "</li>").join("") + "</ul>"); list = []; } };
    for (const line of String(text || "").split(/\r?\n/)) {
      if (/^\s*[-•]\s+/.test(line)) { list.push(line.replace(/^\s*[-•]\s+/, "")); continue; }
      flush();
      if (line.trim()) out.push("<p>" + inline(line) + "</p>");
    }
    flush();
    return out.join("");
  }

  const style = document.createElement("style");
  style.textContent = `
    /* The same working-paper look as the page it floats on: paper, ink, hairlines; green and amber only as signals. */
    #pt-assistant { position: fixed; right: 16px; bottom: 16px; z-index: 1000; font: 400 14px/1.5 "Inter", system-ui, -apple-system, "Segoe UI", sans-serif; font-variant-numeric: tabular-nums;
      --pa-bg: #fffdf8; --pa-ink: #14213d; --pa-muted: #47536b; --pa-line: #e3dccb; --pa-line-strong: #c4baa2; --pa-on: #fffdf8; --pa-tint: #f5f0e4; --pa-ok: #1e7a46; --pa-warn: #8a5a00; --pa-warn-bg: #fbefd2; }
    /* Dark: with the system on the cockpit; with the page's own switch (data-theme) on the case files. */
    @media (prefers-color-scheme: dark) { :root:not([data-theme="light"]) #pt-assistant { --pa-bg: #14213d; --pa-ink: #f4efe3; --pa-muted: #c0c9da; --pa-line: #2a3b60; --pa-line-strong: #46598a; --pa-on: #14213d; --pa-tint: #1b2a4a; --pa-ok: #5fc48d; --pa-warn: #e0b04a; --pa-warn-bg: #3a2c1a; } }
    :root[data-theme="dark"] #pt-assistant { --pa-bg: #14213d; --pa-ink: #f4efe3; --pa-muted: #c0c9da; --pa-line: #2a3b60; --pa-line-strong: #46598a; --pa-on: #14213d; --pa-tint: #1b2a4a; --pa-ok: #5fc48d; --pa-warn: #e0b04a; --pa-warn-bg: #3a2c1a; }
    #pt-assistant * { box-sizing: border-box; }
    #pt-assistant .launch { font: inherit; font-weight: 600; padding: 8px 16px; border-radius: 4px; border: 1px solid var(--pa-ink); background: var(--pa-bg); color: var(--pa-ink); cursor: pointer; }
    #pt-assistant .launch:hover { background: var(--pa-tint); }
    #pt-assistant .launch .dot { display: inline-block; min-width: 20px; padding: 0 4px; margin-left: 8px; border-radius: 4px; border: 1px solid var(--pa-warn); background: var(--pa-warn-bg); color: var(--pa-warn); font-size: 12px; }
    #pt-assistant .launch .dot[hidden] { display: none; }
    #pt-assistant.off .launch { opacity: .5; padding: 4px 12px; }
    #pt-assistant .panel { display: none; width: min(430px, calc(100vw - 32px)); height: min(620px, calc(100vh - 110px)); background: var(--pa-bg); color: var(--pa-ink);
      border: 1px solid var(--pa-line-strong); border-radius: 4px; box-shadow: 0 12px 32px rgb(8 12 26 / .24); flex-direction: column; overflow: hidden; }
    #pt-assistant.open .panel { display: flex; } #pt-assistant.open .launch { display: none; }
    #pt-assistant .head { display: flex; align-items: center; gap: 8px; padding: 8px 12px 8px 16px; border-bottom: 1px solid var(--pa-line); }
    #pt-assistant .head b { font-family: "Space Grotesk", "Inter", system-ui, sans-serif; font-size: 16px; font-weight: 600; white-space: nowrap; } #pt-assistant .head .state { font-size: 12px; color: var(--pa-muted); }
    #pt-assistant .head .state.on::before, #pt-assistant .head .state.busy::before { content: ""; display: inline-block; width: 8px; height: 8px; margin-right: 6px; background: var(--pa-ok); }
    #pt-assistant .head .state.busy::before { background: var(--pa-warn); }
    #pt-assistant .head button { margin-left: auto; }
    #pt-assistant button.plain { font: inherit; font-weight: 600; border: 1px solid var(--pa-line-strong); background: none; color: var(--pa-ink); border-radius: 4px; padding: 2px 8px; cursor: pointer; }
    #pt-assistant button.plain:hover { border-color: var(--pa-ink); }
    #pt-assistant button.link { font: inherit; font-size: 12px; border: 0; background: none; color: var(--pa-muted); text-decoration: underline; text-underline-offset: 2px; cursor: pointer; padding: 0; }
    #pt-assistant button.link:hover { color: var(--pa-ink); }
    #pt-assistant .thread { flex: 1; overflow-y: auto; padding: 12px 16px; display: flex; flex-direction: column; gap: 8px; }
    #pt-assistant .q { align-self: flex-end; max-width: 92%; background: var(--pa-tint); border: 1px solid var(--pa-line); padding: 8px 12px; border-radius: 4px; white-space: pre-wrap; overflow-wrap: anywhere; }
    #pt-assistant .meta { align-self: flex-end; font-size: 12px; color: var(--pa-muted); margin-top: -4px; text-align: right; }
    #pt-assistant .a { align-self: flex-start; max-width: 96%; border: 1px solid var(--pa-line-strong); padding: 8px 12px; border-radius: 4px; overflow-wrap: anywhere; }
    #pt-assistant .a p { margin: 0 0 8px; } #pt-assistant .a p:last-child { margin: 0; } #pt-assistant .a ul { margin: 0 0 8px 16px; padding: 0; }
    #pt-assistant .a code { font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 12px; }
    #pt-assistant .hint { color: var(--pa-muted); font-size: 12px; }
    #pt-assistant .foot { border-top: 1px solid var(--pa-line); padding: 12px 16px; }
    #pt-assistant .about { display: none; font-size: 12px; color: var(--pa-muted); margin-bottom: 8px; } #pt-assistant .about.set { display: block; }
    #pt-assistant textarea { width: 100%; min-height: 64px; resize: vertical; font: inherit; padding: 8px; border-radius: 4px; border: 1px solid var(--pa-muted); background: var(--pa-bg); color: var(--pa-ink); }
    #pt-assistant .row { display: flex; align-items: center; gap: 8px; margin-top: 8px; }
    #pt-assistant .send { font: inherit; font-weight: 600; padding: 4px 16px; border-radius: 4px; border: 1px solid var(--pa-ink); background: var(--pa-ink); color: var(--pa-on); cursor: pointer; }
    #pt-assistant .send:hover:not(:disabled) { background: var(--pa-muted); border-color: var(--pa-muted); }
    #pt-assistant .send:disabled { opacity: .5; cursor: not-allowed; }
  `;
  document.head.appendChild(style);

  const root = document.createElement("div");
  root.id = "pt-assistant";
  root.innerHTML = `
    <button class="launch" type="button">Ask Claude<span class="dot" hidden></span></button>
    <div class="panel" role="dialog" aria-label="Ask the assistant">
      <div class="head"><b>Ask Claude</b><span class="state"></span><button class="plain" type="button" data-pa="close" title="Close (Esc)">Close</button></div>
      <div class="thread"></div>
      <div class="foot">
        <div class="about"></div>
        <textarea placeholder="Ask about what you see: why is this first, what does this document say, what should I check before I decide?" maxlength="2000"></textarea>
        <div class="row"><button class="send" type="button">Ask</button><span class="hint">Ctrl+Enter sends</span>
          <button class="link" type="button" data-pa="copy" style="margin-left:auto">copy for the terminal</button></div>
        <div class="hint" style="margin-top:7px">An explanation from the assistant, not evidence. A question typed here never sends a request or an accusation:
          those stay with your click and your terminal. <button class="link" type="button" data-pa="off">hide this box</button></div>
      </div>
    </div>`;
  document.body.appendChild(root);
  const $ = (sel) => root.querySelector(sel);
  const state = { about: "", thread: [], listening: false, seen: Number(read("pt-assistant-seen") || 0), sending: false, lastHtml: "" };
  if (read(OFF_KEY)) root.classList.add("off");

  function context() {
    const ctx = { page: location.pathname.indexOf("/ui/") === 0 ? "case files" : "cockpit", url: location.pathname + location.search + location.hash };
    const params = new URLSearchParams(location.search);
    for (const name of ["person", "case"]) if (params.get(name)) ctx[name] = params.get(name);
    if (state.about) ctx.about = state.about;
    const title = document.querySelector("#dataset");
    if (title && title.textContent) ctx.dataset = title.textContent;
    return ctx;
  }
  function describe(ctx) {
    return [ctx.about, ctx.person && "person " + ctx.person, ctx.case && "case " + ctx.case, ctx.page].filter(Boolean).join(" · ");
  }

  function render() {
    const answered = state.thread.reduce((n, q) => n + q.answers.length, 0);
    const dot = $(".launch .dot");
    const unread = Math.max(0, answered - state.seen);
    dot.hidden = !unread; dot.textContent = unread;
    $(".launch").firstChild.textContent = root.classList.contains("off") ? "?" : "Ask Claude";
    const open = state.thread.filter((q) => q.status !== "answered").length;
    const st = $(".state");
    st.className = "state " + (state.listening ? "on" : open ? "busy" : "");
    st.textContent = state.listening ? "listening in the terminal" : open ? "busy or not listening: it answers when it is free" : "not listening right now: ask in the terminal";
    const html = state.thread.length ? state.thread.map((q) => `
        <div class="q">${esc(q.text)}</div>
        <div class="meta">${esc((q.ts || "").slice(11, 16))}${q.mode && q.mode !== "live" ? " · " + esc(q.mode) : ""}${describe(q.context || {}) ? " · " + esc(describe(q.context)) : ""} · ${q.status === "answered" ? "answered" : q.status === "picked_up" ? "picked up, being answered" : "received, waiting"}</div>
        ${q.answers.map((a) => `<div class="a">${rich(a.text)}</div>`).join("")}`).join("")
      : '<div class="hint">Nothing asked yet. The question goes to the assistant in your terminal together with what you are looking at (page, person, case), and the answer appears here. It can take a minute when the assistant is in the middle of something.</div>';
    if (html !== state.lastHtml) {
      const box = $(".thread"), atEnd = box.scrollHeight - box.scrollTop - box.clientHeight < 60;
      box.innerHTML = html; state.lastHtml = html;
      if (atEnd || state.sending) box.scrollTop = box.scrollHeight;
    }
    const about = $(".about");
    about.className = "about" + (state.about ? " set" : "");
    about.innerHTML = state.about ? `About: <b>${esc(state.about)}</b> <button class="link" type="button" data-pa="noabout">remove</button>` : "";
    if (root.classList.contains("open") && answered !== state.seen) { state.seen = answered; write("pt-assistant-seen", String(answered)); }
  }

  async function load() {
    try {
      const response = await fetch("/api/assistant", { cache: "no-store" });
      if (!response.ok) return;
      const data = await response.json();
      if (data.disabled) { root.style.display = "none"; return; }       // a read-only server keeps no thread
      root.style.display = "";
      state.thread = data.thread || []; state.listening = !!data.listening;
      render();
    } catch (error) { /* the server is restarting: the next poll tries again */ }
  }

  async function send() {
    const field = $("textarea"), text = field.value.trim();
    if (!text || state.sending) return;
    state.sending = true; $(".send").disabled = true;
    try {
      const response = await fetch("/api/ask", { method: "POST", headers: { "Content-Type": "application/json", "X-Session-Token": window.PT_SESSION },
                                                body: JSON.stringify({ text, context: context() }) });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(data.error || ("HTTP " + response.status));
      field.value = ""; state.about = "";
      state.thread = data.thread || state.thread; state.listening = !!data.listening;
    } catch (error) {
      state.thread = state.thread.concat([{ text, ts: "", context: {}, status: "waiting", answers: [{ text: "This question could not be stored: " + error.message + ". Ask it in the terminal instead." }] }]);
    }
    state.sending = false; $(".send").disabled = false;
    render(); $(".thread").scrollTop = $(".thread").scrollHeight;
  }

  function open(about) {
    if (typeof about === "string") state.about = about;
    root.classList.remove("off"); write(OFF_KEY, null);
    root.classList.add("open"); render(); load();
    setTimeout(() => $("textarea").focus(), 0);
  }

  root.addEventListener("click", (event) => {
    const el = event.target.closest("button"); if (!el) return;
    if (el.classList.contains("launch")) return open();
    if (el.classList.contains("send")) return void send();
    const what = el.dataset.pa;
    if (what === "close") { root.classList.remove("open"); state.about = ""; return render(); }   // the next question starts without an old subject
    if (what === "noabout") { state.about = ""; return render(); }
    if (what === "off") { root.classList.remove("open"); root.classList.add("off"); write(OFF_KEY, "1"); return render(); }
    if (what === "copy") {
      const text = ($("textarea").value.trim() || "(my question)") + "\n[cockpit context: " + JSON.stringify(context()) + "]";
      if (navigator.clipboard) navigator.clipboard.writeText(text).then(() => { el.textContent = "copied"; setTimeout(() => { el.textContent = "copy for the terminal"; }, 1500); }, () => {});
    }
  });
  root.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) { event.preventDefault(); send(); }
    if (event.key === "Escape") { root.classList.remove("open"); state.about = ""; render(); }
  });

  window.ptAsk = open;
  window.ptAssistant = { open, load };
  load();
  setInterval(() => {
    const waiting = state.thread.some((q) => q.status !== "answered");
    if (root.classList.contains("open") || waiting || Date.now() % 15000 < 2600) load();
  }, 2500);
  window.dispatchEvent(new Event("pt-assistant-ready"));
})();
