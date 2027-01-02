/* HoopLife sohbeti: panel acilinca baglanir; kapaliyken dakikada bir yeni mesaj var mi diye bakar.
   Oyun odalarindaki "Send to chat" dugmeleri (data-chat-invite) odayi sohbete davet olarak gonderir. */
(function () {
  "use strict";
  const panel = document.getElementById("chat-panel");
  if (!panel) return;
  const list = document.getElementById("chat-list");
  const form = document.getElementById("chat-form");
  const nameIn = document.getElementById("chat-name");
  const textIn = document.getElementById("chat-text");
  const online = document.getElementById("chat-online");
  const navOnline = document.getElementById("chat-nav-online");
  const load = (k, d) => { try { return JSON.parse(localStorage.getItem(k)) || d; } catch (e) { return d; } };
  const save = (k, v) => { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) {} };
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const toast = (m, err) => (window.HL && HL.toast ? HL.toast(m, err) : null);
  const cid = load("hl_grid_cid", null) || (() => { const v = Math.random().toString(36).slice(2) + Date.now().toString(36); save("hl_grid_cid", v); return v; })();
  let name = load("hl_grid_name", "");
  let me = "", admin = false, ws = null, items = [], retry = 0, isOpen = false, siteN = 0, chatN = 0;
  // sitede su an (uye olmayanlar dahil) ve sohbette kac kisi var
  function paintOnline() {
    if (online) online.textContent = siteN > 1 ? `${siteN} on HoopLife now` + (chatN > 1 ? ` · ${chatN} in chat` : "") : "You're the only one here";
    if (navOnline) navOnline.textContent = siteN > 1 ? `${siteN} online` : "";
  }

  function setDot(on) { document.querySelectorAll(".chat-dot").forEach((d) => { d.hidden = !on; }); }
  function markSeen() { if (items.length) save("hl_chat_seen", items[items.length - 1].id); setDot(false); }
  function hhmm(ts) { const d = new Date(ts * 1000); return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }); }

  function itemHtml(x) {
    const tools = admin ? `<button class="chat-x" data-del="${esc(x.id)}" title="Delete">delete</button><button class="chat-x" data-mute="${esc(x.id)}" title="Mute this person">mute</button>` : "";
    if (x.kind === "invite") {
      return `<div class="chat-inv${x.open ? "" : " is-closed"}" data-id="${esc(x.id)}"><div class="ci-top">${esc(x.name)} started a game <time>${hhmm(x.ts)}</time>${tools}</div>
        <div class="ci-title">${esc(x.title)}</div><div class="ci-sub">${esc(x.sub)}</div>
        ${x.open ? `<a class="btn btn-sm btn-primary" href="${esc(x.url)}">Join</a>` : `<span class="small muted">Room closed or full</span>`}</div>`;
    }
    return `<div class="chat-msg${x.admin ? " is-admin" : ""}" data-id="${esc(x.id)}"><b>${esc(x.name)}</b>${x.pro ? '<i class="pro-tag">PRO</i>' : ""}${esc(x.text)}<time>${hhmm(x.ts)}</time>${tools}</div>`;
  }
  function draw() {
    const atBottom = list.scrollHeight - list.scrollTop - list.clientHeight < 80;
    list.innerHTML = items.length ? items.map(itemHtml).join("") : `<p class="chat-empty">No messages yet. Say hi, or start a live game and invite people.</p>`;
    if (atBottom || !list.dataset.drawn) list.scrollTop = list.scrollHeight;
    list.dataset.drawn = "1";
  }
  function needName() { nameIn.hidden = !!(me || name); }

  function connect() {
    if (ws && ws.readyState <= 1) return;
    ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws/chat`);
    ws.onopen = () => { retry = 0; ws.send(JSON.stringify({ t: "hello", cid, name })); };
    ws.onmessage = (ev) => {
      let m; try { m = JSON.parse(ev.data); } catch (e) { return; }
      if (m.t === "history") { items = m.items || []; admin = !!m.admin; me = m.me || ""; needName(); draw(); if (isOpen) markSeen(); }
      else if (m.t === "msg") { items.push(m.item); items = items.slice(-80); draw(); if (isOpen) markSeen(); else setDot(true); }
      else if (m.t === "del") { const gone = new Set(m.ids); items = items.filter((x) => !gone.has(x.id)); draw(); }
      else if (m.t === "online") { chatN = m.n || 0; if (m.site) siteN = m.site; paintOnline(); }
      else if (m.t === "error") toast(m.text, true);
    };
    ws.onclose = () => { if (isOpen && retry < 6) setTimeout(connect, 800 * ++retry); };
  }

  function open() {
    isOpen = true; panel.hidden = false; document.body.classList.add("chat-on"); needName(); connect(); markSeen();
    setTimeout(() => (nameIn.hidden ? textIn : nameIn).focus(), 50);
  }
  function close() { isOpen = false; panel.hidden = true; document.body.classList.remove("chat-on"); if (ws) { try { ws.close(); } catch (e) {} ws = null; } }

  document.addEventListener("click", async (e) => {
    if (e.target.closest("[data-chat-open]")) { e.preventDefault(); document.getElementById("drawer")?.classList.remove("is-open"); document.getElementById("scrim")?.setAttribute("hidden", ""); return isOpen ? close() : open(); }
    if (e.target.closest("[data-chat-close]")) return close();
    const del = e.target.closest("[data-del]"), mute = e.target.closest("[data-mute]");
    if ((del || mute) && ws) { ws.send(JSON.stringify({ t: del ? "del" : "mute", id: (del || mute).dataset[del ? "del" : "mute"] })); return; }
    const inv = e.target.closest("[data-chat-invite]");
    if (inv) { e.preventDefault(); invite(inv.dataset.game, inv.dataset.code); }
  });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && isOpen) close(); });

  form.addEventListener("submit", (e) => {
    e.preventDefault();
    if (!me && !name) {
      const n = nameIn.value.trim();
      if (n.length < 2) { toast("Pick a name (2+ letters).", true); nameIn.focus(); return; }
      name = n; save("hl_grid_name", n); needName();
    }
    const text = textIn.value.trim();
    if (!text || !ws || ws.readyState !== 1) return;
    ws.send(JSON.stringify({ t: "msg", text, name }));
    textIn.value = "";
  });

  async function invite(game, code) {
    if (!me && !name) {
      const n = (window.prompt("Your name for the chat:", "") || "").trim();
      if (n.length < 2) return;
      name = n; save("hl_grid_name", n);
    }
    try {
      const r = await fetch("/api/chat/invite", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ game, code, cid, name }) });
      const d = await r.json();
      if (!r.ok) { toast(d.error || "Couldn't send the invite.", true); return; }
      toast(d.dup ? "Already in the chat." : "Invite sent to the chat.");
      open();
    } catch (err) { toast("Couldn't send the invite.", true); }
  }
  window.HLChat = { open, close, invite };

  // dakikada bir: sitedeki kisi sayisi (bu sekme de sayilir) ve kapaliyken yeni mesaj rozeti
  let lastPeek = 0;
  async function peek() {
    if (document.hidden || Date.now() - lastPeek < 10000) return;
    lastPeek = Date.now();
    try {
      const d = await (await fetch("/api/chat/latest?c=" + encodeURIComponent(cid))).json();
      if (!isOpen && d.id && d.id !== load("hl_chat_seen", "")) setDot(true);
      siteN = d.online || 0;
      if (!isOpen) chatN = d.chat || 0;
      paintOnline();
    } catch (e) {}
  }
  setTimeout(peek, 1500);
  setInterval(peek, 60000);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) peek(); });
})();
