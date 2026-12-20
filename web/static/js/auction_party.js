// NBA Auction - Party modu (2-8 kisi, canli acik artirma). Kurallar sunucuda
// (services/auction_party.py). Burada lobi, canli teklif ekrani, takimlar ve siralama.
(function () {
  const { $, toast, escapeHtml: h } = window.HL;
  const D = JSON.parse($("#au-data").textContent);
  const app = $("#au-app");
  const load = (k, d) => { try { return JSON.parse(localStorage.getItem(k)) || d; } catch (e) { return d; } };
  const save = (k, v) => { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) {} };
  const cid = load("hl_grid_cid", null) || (() => { const v = Math.random().toString(36).slice(2) + Date.now().toString(36); save("hl_grid_cid", v); return v; })();
  const photo = (id) => `https://a.espncdn.com/combiner/i?img=/i/headshots/nba/players/full/${id}.png&w=220&h=160`;
  const initials = (n) => n.split(" ").filter(Boolean).slice(0, 2).map((w) => w[0]).join("");
  const era = (p) => (p.cur ? `${p.y0}-now` : `${p.y0}-${String(p.y1).slice(-2)}`);
  const face = (p, cls) => `<span class="au-face ${cls || ""}">${p.photo ? `<img src="${photo(p.id)}" alt="" onerror="this.remove()">` : ""}<em>${h(initials(p.name))}</em></span>`;
  const SCORING = { judge: "100-point score", h2h3: "H2H: PTS REB AST", h2h5: "H2H: 5 categories" };
  let name = load("hl_grid_name", "") || D.me || "";
  let ws = null, S = null, chat = [], retry = 0, leftAt = 0, leftMax = 12, lastEvent = "";

  const send = (o) => { if (ws && ws.readyState === 1) { ws.send(JSON.stringify(o)); return true; } return false; };
  const modeLabel = () => `Party · ${S.blind ? "Blind draft" : "Open draft"} · ${SCORING[S.scoring]}`;
  const teamName = (i) => (S.teams[i] ? S.teams[i].name : "");

  function askName() {
    app.innerHTML = `<section class="card au-join"><div class="card-title">Join the party auction</div>
      <p class="small muted">Up to ${8} players get $${D.money} each. Everyone bids at once, the clock decides. Build the best five.</p>
      <form id="au-nf" class="ezr-row"><input class="input" id="au-name" maxlength="20" value="${h(name)}" placeholder="Your name" required><button class="btn btn-primary">Join</button></form></section>`;
    $("#au-nf").addEventListener("submit", (e) => {
      e.preventDefault();
      const n = $("#au-name").value.trim();
      if (n.length < 2) return toast("Name needs 2+ letters.", true);
      name = n; save("hl_grid_name", n); connect();
    });
  }

  function connect() {
    const proto = location.protocol === "https:" ? "wss" : "ws";
    ws = new WebSocket(`${proto}://${location.host}/ws/auction/${D.room.code}`);
    ws.onopen = () => { retry = 0; send({ t: "hello", cid, name }); };
    ws.onmessage = (ev) => {
      const m = JSON.parse(ev.data);
      if (m.t === "state") apply(m);
      else if (m.t === "joined") toast(m.watching ? `${m.name} is watching.` : `${m.name} joined.`);
      else if (m.t === "started") { if (window.gtag) gtag("event", "auction_party_start", {}); }
      else if (m.t === "round") toast(`${m.by} wants another round.`);
      else if (m.t === "chatlog") { chat = m.items; paintChat(); }
      else if (m.t === "chat") { chat.push(m); chat = chat.slice(-80); paintChat(); }
      else if (m.t === "error") toast(m.text, true);
      else if (m.t === "gone") { retry = 99; app.innerHTML = '<p class="muted">This game has ended. <a href="/auction">Start a new one</a></p>'; }
    };
    ws.onclose = () => { if (retry < 8) { retry += 1; setTimeout(connect, 800 * retry); } };
  }

  function apply(m) {
    const prev = S;
    S = m;
    if (m.left != null) {
      leftAt = performance.now() + m.left * 1000;
      if (!prev || prev.lot_no !== m.lot_no || prev.round !== m.round) leftMax = Math.max(m.left, 1);
      else leftMax = Math.max(leftMax, m.left);
    } else leftAt = 0;
    // Bildirimler: baskasi aldi, teklifin gecildi
    const ev = m.events.length ? m.events[m.events.length - 1] : null;
    const sig = ev ? `${m.round}:${m.events.length}:${ev.kind}:${ev.seat}:${ev.price}:${m.sold}` : "";
    if (prev && prev.round === m.round && sig !== lastEvent && m.phase === "live") {
      if (prev.bidder === m.you && m.bidder !== m.you && prev.lot_no === m.lot_no && m.bidder != null) {
        toast(`${teamName(m.bidder)} outbid you: $${m.bid}`);
        if (navigator.vibrate) navigator.vibrate(60);
      }
      if (m.sold > prev.sold) {
        const sold = m.events.filter((e) => e.kind === "sold").slice(-(m.sold - prev.sold));
        sold.forEach((e) => { if (e.seat === m.you) toast(`You bought ${e.name} for $${e.price}`); });
      }
    }
    lastEvent = sig;
    if (prev && prev.phase !== "done" && m.phase === "done" && window.gtag) gtag("event", "auction_end", { mode: "party" });
    paint();
  }

  // ---------------- lobi ----------------
  function lobbyHtml() {
    const me = S.you, full = S.teams.length >= S.max_seats;
    const rows = S.teams.map((t) => {
      const removable = S.host && t.seat !== me && (t.bot || !t.online);
      return `<li class="aup-player ${t.seat === me ? "you" : ""}"><span class="au-face"><em>${h(initials(t.name))}</em></span>
        <b>${h(t.name)}</b>${t.host ? ' <small class="chip">host</small>' : ""}${t.bot ? ' <small class="dim">bot</small>' : ""}${t.seat === me ? ' <small class="dim">you</small>' : ""}${!t.online ? ' <small class="warn">away</small>' : ""}
        ${removable ? `<button class="btn btn-sm btn-ghost" data-remove="${t.seat}">Remove</button>` : ""}</li>`;
    }).join("");
    const host = S.teams.find((t) => t.host);
    let action;
    if (me == null) action = `<p class="small muted">This party is full (${S.max_seats} players). You are watching and will get a seat if one opens before the next game.</p>`;
    else if (S.host) action = `<div class="gr-actions">
        <button class="btn btn-primary" id="aup-start" ${S.teams.length < S.min_seats ? "disabled" : ""}>Start the auction</button>
        <button class="btn" id="aup-bot" ${full ? "disabled" : ""}>Add a bot</button></div>
        <p class="tiny dim">${S.teams.length < S.min_seats ? "You need at least one more player or a bot." : `${S.teams.length} players, ${S.teams.length * D.roster} picks. Late arrivals can join the next game.`}</p>`;
    else action = `<p class="small muted">Waiting for ${h(host ? host.name : "the host")} to start the auction.</p>`;
    return `<section class="card au-wait-box aup-lobby">
      <div class="card-title">Party lobby <span class="dim small">${S.teams.length}/${S.max_seats}</span></div>
      <p class="small muted">${modeLabel()}. Everyone bids at the same time: each bid resets the clock, the top bid when it runs out wins the player.</p>
      <ul class="aup-players">${rows}</ul>
      <div class="ezr-row"><input class="input" readonly id="au-link" value="${h(location.origin + location.pathname)}"><button class="btn ${S.host ? "" : "btn-primary"}" id="au-copy">Copy invite link</button><button class="btn btn-sm chat-invite-btn" data-chat-invite data-game="auction-party" data-code="${h(location.pathname.split("/").pop())}">Send to chat</button></div>
      ${action}</section>`;
  }

  // ---------------- canli ----------------
  function lotHtml() {
    const p = S.lot;
    let info;
    if (!p) info = '<div class="au-lot-info"><h2>...</h2></div>';
    else if (p.blind) info = `<span class="au-face big au-mystery"><em>?</em></span><div class="au-lot-info"><div class="small muted">Mystery player</div><h2>${h(p.category)}</h2></div>`;
    else {
      const bits = [`${Number(p.pts).toFixed(1)} PTS`, `${Number(p.reb).toFixed(1)} REB`, `${Number(p.ast).toFixed(1)} AST`];
      if (S.scoring === "h2h5") bits.push(`${Number(p.stl).toFixed(1)} STL`, `${Number(p.blk).toFixed(1)} BLK`);
      const honors = [p.mvp ? `${p.mvp}x MVP` : "", p.ring ? `${p.ring}x champion` : "", p.as ? `${p.as}x All-Star` : ""].filter(Boolean);
      info = `${face(p, "big")}<div class="au-lot-info"><h2>${h(p.name)}</h2>
        <div class="small muted">${p.pos} · ${p.cur ? `active since ${p.y0}` : `${p.y0}-${p.y1}`}</div>
        <div class="au-stats">${bits.map((b) => `<span>${b}</span>`).join("")}</div>
        ${honors.length ? `<div class="small">${honors.join(" · ")}</div>` : '<div class="small dim">No major honors</div>'}</div>`;
    }
    const sold = S.events.filter((e) => e.kind === "sold");
    const last = S.blind && sold.length ? sold[sold.length - 1] : null;
    const mine = S.bidder === S.you;
    return `<section class="card au-lot aup-lot">
      <div class="au-mode tiny dim">${modeLabel()}</div>
      ${last ? `<div class="au-reveal small">Revealed: <b>${h(last.name)}</b> went to ${h(last.seat_name)} for $${last.price}</div>` : ""}
      <div class="au-lot-top"><span class="dim small">Pick ${Math.min(S.sold + 1, S.picks)} of ${S.picks}</span><span class="au-clock"><i id="au-clock-bar"></i></span><span class="small" id="au-clock-txt"></span></div>
      <div class="au-lot-main">${info}
        <div class="au-bid"><small>${S.bidder != null ? (mine ? "You lead" : h(teamName(S.bidder))) : "No bid"}</small><strong class="${mine ? "good" : ""}">$${S.bid}</strong></div></div>
      ${controlsHtml()}</section>`;
  }

  function controlsHtml() {
    if (S.you == null) return '<p class="au-wait small muted">You are watching this game. You get a seat in the next one.</p>';
    const t = S.teams[S.you];
    if (S.bidder === S.you) return `<p class="au-wait small"><b class="good">You have the top bid.</b> <span class="muted">Hold on until the clock runs out.</span></p>`;
    if (!S.can_bid) {
      const why = t.roster.length >= D.roster ? "Your five is complete. Sit back and watch the others." : `You have $${t.money} for ${D.roster - t.roster.length} open spot${D.roster - t.roster.length === 1 ? "" : "s"}, so you cannot go above $${S.limit}.`;
      return `<p class="au-wait small muted">${why}</p>`;
    }
    const min = S.bid + 1;
    const opts = [...new Set([min, min + 1, min + 4, S.limit].filter((v) => v >= min && v <= S.limit))];
    return `<div class="au-ctl">${opts.map((v, i) => `<button class="btn ${i === 0 ? "btn-primary" : ""}" data-bid="${v}">${v === S.limit && opts.length > 1 ? "Max " : ""}$${v}</button>`).join("")}</div>
      ${S.limit > min ? `<form id="au-bf" class="au-manual"><label for="au-amt">Your bid</label><span class="au-dollar">$</span><input class="input" id="au-amt" type="number" inputmode="numeric" min="${min}" max="${S.limit}" step="1" value="${min}"><button class="btn">Bid</button></form>` : ""}
      <div class="tiny dim">Anyone can bid at any time. Each bid puts at least ${7} seconds back on the clock. You can go up to $${S.limit}.</div>`;
  }

  function teamCard(t) {
    const you = t.seat === S.you, lead = S.phase === "live" && S.bidder === t.seat;
    const slots = [];
    for (let i = 0; i < D.roster; i++) {
      const p = t.roster[i];
      slots.push(p ? `<li title="${h(p.name)}, ${era(p)}">${face(p)}<div><b>${h(p.name)}</b><small>${p.pos}</small></div><i>$${p.price}</i></li>` : '<li class="open"><span class="au-face"></span><div><small>Open</small></div></li>');
    }
    return `<section class="card au-team aup-team ${lead ? "active" : ""} ${you ? "you" : ""}">
      <div class="au-team-h"><span><b>${h(t.name)}</b>${you ? ' <small class="dim">you</small>' : ""}${t.bot ? ' <small class="dim">bot</small>' : ""}${t.online ? "" : ' <small class="warn">away</small>'}</span><strong>$${t.money}</strong></div>
      <ul class="au-slots">${slots.join("")}</ul></section>`;
  }

  function teamsHtml() {
    const order = S.teams.slice().sort((a, b) => (b.seat === S.you) - (a.seat === S.you) || a.seat - b.seat);
    return `<div class="aup-teams">${order.map(teamCard).join("")}</div>`;
  }

  function logHtml() {
    const rows = S.events.slice().reverse().slice(0, 10).map((e) => {
      if (e.kind === "sold") return `<div><b>${h(e.seat_name)}</b> ${e.auto ? "took" : "bought"} ${h(e.name)} <span class="dim">for $${e.price}</span></div>`;
      if (e.kind === "open") return `<div class="dim">${h(e.seat_name)} opened at $1</div>`;
      return `<div class="dim">${h(e.seat_name)} bid $${e.price}</div>`;
    }).join("");
    return rows ? `<section class="card au-log"><div class="card-title">Auction log</div>${rows}</section>` : "";
  }

  function chatHtml() {
    return `<aside class="card ezr-chat au-chat"><div class="card-title">Chat</div><div class="ezr-chat-list" id="au-chat-list"></div>
      <form id="au-cf" class="ezr-row"><input class="input" id="au-msg" maxlength="300" placeholder="Message" autocomplete="off"><button class="btn btn-sm btn-primary">Send</button></form></aside>`;
  }
  function paintChat() {
    const box = document.getElementById("au-chat-list");
    if (!box) return;
    box.innerHTML = chat.map((c) => `<div><b>${h(c.name)}</b> ${h(c.text)}</div>`).join("") || '<div class="dim small">Talk some trash.</div>';
    box.scrollTop = box.scrollHeight;
  }

  // ---------------- sonuc ----------------
  function resultHtml() {
    const R = S.result, H = R.h2h;
    const nm = (i) => h(teamName(i));
    const title = R.winner == null ? "It's a tie at the top" : `${nm(R.winner)} wins the party`;
    const place = R.ranking.indexOf(S.you);
    const rows = R.ranking.map((i, k) => {
      const t = R.teams[i];
      return `<details class="aup-rank ${k === 0 ? "won" : ""} ${i === S.you ? "you" : ""}" ${k === 0 || i === S.you ? "open" : ""}>
        <summary><span class="aup-pos">${k + 1}</span><b>${nm(i)}</b><span class="aup-score">${H ? `${H.points[i]} pts <small class="dim">${t.total.toFixed(1)}</small>` : t.total.toFixed(1)}</span></summary>
        <ul class="au-final">${t.lineup.map((x) => `<li><i>${x.slot}</i><span>${h(x.name)}</span><em>${x.ovr}</em>${x.price ? `<small>$${x.price}</small>` : ""}</li>`).join("")}</ul>
        <div class="au-cats">${t.cats.map((c) => `<div><span>${c.label}</span><span class="au-meter"><i style="width:${Math.round(100 * c.v / c.max)}%"></i></span><b>${c.v.toFixed(1)}<small>/${c.max}</small></b></div>`).join("")}
          ${t.chemistry ? `<div><span>Real teammates</span><span class="au-meter"><i style="width:${Math.round(100 * t.chemistry / 3)}%"></i></span><b>+${t.chemistry}</b></div>` : ""}</div>
        <p class="tiny dim">$${t.money_left} left unspent</p></details>`;
    }).join("");
    const table = H ? `<div class="table-wrap"><table class="au-h2h"><thead><tr><th>Career averages, added up</th>${R.ranking.map((i) => `<th>${nm(i)}</th>`).join("")}</tr></thead><tbody>
      ${H.cats.map((c) => `<tr><td>${c.label}</td>${R.ranking.map((i) => `<td class="${c.best.includes(i) ? "won" : ""}">${c.vals[i].toFixed(1)}</td>`).join("")}</tr>`).join("")}
      <tr class="au-h2h-total"><td>Category points</td>${R.ranking.map((i) => `<td>${H.points[i]}</td>`).join("")}</tr></tbody></table></div>
      <p class="tiny dim">One point for every team you beat in a category, half a point for a tie.</p>` : "";
    return `<section class="card au-result">
      <div class="au-mode tiny dim">${modeLabel()}</div>
      <div class="au-winner">${title}</div>
      ${place >= 0 ? `<p class="small">You finished <b>${ordinal(place + 1)}</b> of ${R.ranking.length}.</p>` : ""}
      <p class="au-verdict">${h(R.verdict)}</p>
      <div class="tiny dim">${H ? "Decided on career averages. Overall score breaks a tie." : "Scored by the HoopLife formula"}</div>
      ${table}
      <div class="aup-ranks">${rows}</div>
      <div class="gr-actions">${place >= 0 ? '<button class="btn btn-primary" id="au-share">Share result</button>' : ""}${S.you != null ? '<button class="btn" id="au-next">Play again</button>' : ""}<a class="btn btn-ghost" href="/auction">New game</a></div></section>`;
  }
  const ordinal = (n) => n + (["th", "st", "nd", "rd"][(n % 100 > 10 && n % 100 < 14) ? 0 : n % 10] || "th");

  function paint() {
    if (!S) return;
    if (!document.getElementById("au-main")) {
      app.innerHTML = `<div class="au-game"><div id="au-main"></div><div class="au-side"><div id="au-log-slot"></div>${chatHtml()}</div></div>`;
      paintChat();
    }
    let mid;
    if (S.phase === "waiting") mid = lobbyHtml();
    else if (S.phase === "done") mid = resultHtml();
    else mid = lotHtml() + teamsHtml();
    // Elle yazilan teklif kutusu her durumda yeniden cizilir; yazilan deger korunsun
    const amt = document.getElementById("au-amt");
    const keep = amt && document.activeElement === amt ? amt.value : null;
    document.getElementById("au-main").innerHTML = mid;
    if (keep != null) { const n = document.getElementById("au-amt"); if (n) { n.value = keep; n.focus(); } }
    document.getElementById("au-log-slot").innerHTML = S.phase === "live" ? logHtml() : "";
    tick();
  }

  function tick() {
    const bar = document.getElementById("au-clock-bar"), txt = document.getElementById("au-clock-txt");
    if (!bar || !S || S.phase !== "live" || !leftAt) return;
    const left = Math.max(0, (leftAt - performance.now()) / 1000);
    bar.style.width = `${Math.min(100, 100 * left / leftMax)}%`;
    bar.classList.toggle("low", left <= 3);
    txt.textContent = `${Math.ceil(left)}s`;
  }
  setInterval(tick, 150);

  async function share() {
    const R = S.result, me = S.you, t = R.teams[me], place = R.ranking.indexOf(me) + 1;
    const text = `NBA Auction party: I finished ${ordinal(place)} of ${R.ranking.length}. My five for $${D.money}: ${t.lineup.filter((x) => !x.filler).map((x) => x.name).join(", ")}. Start a party: ${location.origin}/auction?ref=auction-party${window.HL.inv()}`;
    if (window.gtag) gtag("event", "auction_share", { result: `party-${place}` });
    const btn = document.getElementById("au-share"); if (btn) btn.classList.add("is-loading");
    try {
      const K = window.HLCard;
      const { cv, g } = await K.base("NBA AUCTION PARTY", "");
      K.text(g, ordinal(place), K.W / 2, 340, { weight: 900, size: 170, align: "center", color: place === 1 ? K.C.gold : "#fff" });
      K.pill(g, `OF ${R.ranking.length}`, K.W / 2, 400, { bg: place === 1 ? K.C.gold : "rgba(255,255,255,.12)", color: place === 1 ? "#1B1300" : "#fff", size: 30, h: 56, padX: 26 });
      K.text(g, R.h2h ? `${R.h2h.points[me]} category points` : `${t.total.toFixed(1)} points`, K.W / 2, 482, { weight: 800, size: 30, color: K.C.muted, align: "center" });
      t.lineup.forEach((x, i) => {
        const by = 540 + i * 92;
        K.rr(g, 120, by, K.W - 240, 78, 18); g.fillStyle = "rgba(255,255,255,.07)"; g.fill();
        K.text(g, x.slot, 150, by + 50, { weight: 900, size: 28, color: K.C.gold });
        K.text(g, x.name, 235, by + 50, { weight: 800, size: 32 });
        if (x.price) K.text(g, `$${x.price}`, K.W - 150, by + 50, { weight: 900, size: 32, align: "right" });
      });
      K.footer(g, "/auction", "Start a party");
      await K.share(cv, { filename: "nba-auction-party.png", text, title: "NBA Auction" });
    } catch (err) {
      try { await navigator.clipboard.writeText(text); toast("Result copied."); } catch (e2) { window.prompt("Copy:", text); }
    } finally { if (btn) btn.classList.remove("is-loading"); }
  }

  const lockBids = () => app.querySelectorAll(".au-ctl button, #au-bf button").forEach((x) => { x.disabled = true; });
  app.addEventListener("click", async (e) => {
    const b = e.target.closest("[data-bid]");
    if (b && S) { send({ t: "bid", amount: +b.dataset.bid, round: S.round, lot: S.lot_no }); lockBids(); return; }
    const r = e.target.closest("[data-remove]");
    if (r) return send({ t: "remove", seat: +r.dataset.remove });
    if (e.target.closest("#aup-bot")) return send({ t: "add_bot" });
    if (e.target.closest("#aup-start")) return send({ t: "start" });
    if (e.target.closest("#au-next")) return send({ t: "next" });
    if (e.target.closest("#au-share")) return share();
    if (e.target.closest("#au-copy")) {
      const url = location.origin + location.pathname;
      if (navigator.share && matchMedia("(pointer: coarse)").matches) { try { await navigator.share({ title: "NBA Auction party - join me", url }); return; } catch (err) { if (err.name === "AbortError") return; } }
      try { await navigator.clipboard.writeText(url); toast("Invite link copied."); } catch (err) { window.prompt("Copy the link:", url); }
    }
  });
  app.addEventListener("submit", (e) => {
    if (e.target.id === "au-bf") {
      e.preventDefault();
      const v = parseInt(document.getElementById("au-amt").value, 10);
      if (!(v > S.bid && v <= S.limit)) return toast(`Bid between $${S.bid + 1} and $${S.limit}.`, true);
      send({ t: "bid", amount: v, round: S.round, lot: S.lot_no });
      lockBids();
      return;
    }
    if (e.target.id !== "au-cf") return;
    e.preventDefault();
    const inp = document.getElementById("au-msg");
    const text = inp.value.trim();
    if (text) { send({ t: "chat", text }); inp.value = ""; }
  });
  setInterval(() => send({ t: "ping" }), 25000);

  if (!D.room.exists) app.innerHTML = '<p class="muted">This game has ended. <a href="/auction">Start a new one</a></p>';
  else if (name.length >= 2) connect();
  else askName();
})();
