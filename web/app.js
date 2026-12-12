// Talent Market Scout dashboard. Plain JS, no build step.
// Voice uses the browser's Web Speech API; typing works the same everywhere.

const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

const S = { voice: false, runId: null, idx: 0, es: null, data: null, qQueue: [], answers: {}, curQ: null, phase: "idle", t0: 0, timer: null };

// ------------------------------------------------------------------ boot
async function boot() {
  try {
    const c = await (await fetch("/api/config")).json();
    S.offline = c.offline_jobs;
    const parts = [];
    parts.push(c.stub_llm ? "<b>Demo mode</b>: no AI key set, simple rules write the text" : `Written by ${esc(c.llm)}`);
    parts.push(c.offline_jobs ? "<b>sample job ads</b>, not real ones (no job-site key set)" : "live job ads");
    if (c.chaos) parts.push(`chaos ${Math.round(c.chaos * 100)}%`);
    $("mode").innerHTML = parts.join(" · ");
  } catch (e) { $("mode").textContent = "Server not reachable"; }
  loadHistory();
  $("homeLink").onclick = (e) => { e.preventDefault(); goHome(); };
  window.addEventListener("popstate", route);
  route();
  $("newBtn").onclick = openIntake;
  $("send").onclick = sendInput;
  $("say").addEventListener("keydown", (e) => { if (e.key === "Enter") sendInput(); });
  setupVoice();
  setupExport();
  setClientView(true); // the dashboard always shows the client view; the internal version is a download only
  // From the front page: /dashboard?q=Data%20Analyst%2C%20Manchester starts that brief straight away
  const q = new URLSearchParams(location.search).get("q");
  if (q && !briefIdFromUrl()) {
    history.replaceState({}, "", "/dashboard");
    openIntake();
    $("say").value = q.slice(0, 200);
    sendInput();
  } else if (new URLSearchParams(location.search).has("new")) {
    history.replaceState({}, "", "/dashboard");
    openIntake();
  }
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") { closeDrawer(); } });
}

async function loadHistory() {
  const h = await (await fetch("/api/history")).json();
  $("history").innerHTML = h.length ? h.map((x) => `
    <li data-id="${esc(x.id)}" class="${x.id === S.runId ? "active" : ""}">
      <div class="h-role">${esc(x.role)}</div>
      <div class="h-meta">${esc(x.location)} · ${esc(x.outlook)} · ${esc(x.postings)} job ads</div>
    </li>`).join("") : `<li class="muted" style="cursor:default">No briefs yet</li>`;
  $("history").querySelectorAll("li[data-id]").forEach((li) => (li.onclick = () => openPast(li.dataset.id)));
}

// ------------------------------------------------------------------ links: every brief has its own address (/brief/<id>)
const briefIdFromUrl = () => (location.pathname.match(/^\/brief\/([\w-]+)\/?$/) || [])[1] || null;
function route() {
  const id = briefIdFromUrl();
  if (id) openPast(id, false);
  else { S.runId = null; S.data = null; show("empty"); loadHistory(); }
}
function goHome() {
  if (location.pathname !== "/dashboard") history.pushState({}, "", "/dashboard");
  route();
}

async function openPast(id, push = true) {
  S.runId = id;
  if (push && briefIdFromUrl() !== id) history.pushState({ id }, "", `/brief/${id}`);
  const r = await fetch(`/api/runs/${id}`);
  if (!r.ok) { show("notFound"); return; }
  S.data = await r.json();
  document.title = `${S.data.brief.role} · ${S.data.brief.location} · Talent Market Scout`;
  show("brief");
  renderBrief();
  loadHistory();
}

function show(which) {
  $("empty").classList.toggle("hidden", which !== "empty");
  $("notFound").classList.toggle("hidden", which !== "notFound");
  // A brief has its own section menu; the list of other briefs only shows on the start page.
  $("recentGroup").classList.toggle("hidden", which !== "empty" && which !== "notFound");
  if (which === "empty" || which === "notFound") document.title = "Talent Market Scout";
  $("progress").classList.toggle("hidden", which !== "progress" && which !== "progress+brief");
  $("brief").classList.toggle("hidden", which !== "brief" && which !== "progress+brief");
  if (which !== "plan") $("planCard").classList.add("hidden");
  if (which === "empty" || which === "progress") $("sectionNav").innerHTML = "";
}

// ------------------------------------------------------------------ voice
let recog = null, listening = false;
function setupVoice() {
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SR) {
    $("mic").disabled = true;
    $("voiceNote").textContent = "Voice needs Chrome or Edge. Typing works everywhere.";
    return;
  }
  recog = new SR();
  recog.lang = navigator.language || "en-US";
  recog.interimResults = true;
  recog.continuous = false;
  recog.onresult = (e) => {
    const t = Array.from(e.results).map((r) => r[0].transcript).join(" ");
    $("say").value = t;
    if (e.results[e.results.length - 1].isFinal) { stopListening(); sendInput(); }
  };
  recog.onerror = (e) => {
    stopListening();
    const why = {
      "not-allowed": "The microphone is blocked. Allow it from the icon in the address bar, or type instead.",
      "service-not-allowed": "This browser does not allow voice input here. Try Chrome or Edge, or type instead.",
      "audio-capture": "No microphone was found. Plug one in, or type instead.",
      network: "Voice input could not reach the browser's speech service. Try Chrome or Edge, or type instead.",
      "no-speech": "I did not hear anything. Tap the mic and speak, or type instead.",
    }[e.error];
    if (why) { $("voiceNote").textContent = why; noteSay(why); }
  };
  recog.onend = () => stopListening();
  $("mic").onclick = () => { S.voice = true; listening ? recog.stop() : startListening(); };
}
function startListening() {
  if (!recog) return;
  window.speechSynthesis?.cancel();
  try { recog.start(); listening = true; $("mic").classList.add("on"); $("say").placeholder = "Listening…"; } catch (e) { /* already started */ }
}
function stopListening() { listening = false; $("mic").classList.remove("on"); $("say").placeholder = "Type or tap the mic"; }
function speak(text, then) {
  if (!$("speakOut").checked || !window.speechSynthesis) { then && then(); return; }
  const u = new SpeechSynthesisUtterance(text);
  u.rate = 1.02;
  u.onend = () => { then && then(); };
  window.speechSynthesis.cancel();
  window.speechSynthesis.speak(u);
}

// ------------------------------------------------------------------ intake conversation
function openIntake() {
  $("intake").classList.remove("hidden");
  $("chat").innerHTML = "";
  S.phase = "request"; S.answers = {}; S.qQueue = []; S.curQ = null;
  const hello = "Which role are you hiring for, and where?";
  agentSay(hello);
  speak(hello);
  $("say").value = "";
  setTimeout(() => $("say").focus(), 50);
}
// The × button: closing while the agent is reading the request or waiting for answers stops that run,
// so nothing is left paused on the server and the page does not show a timer that never ends.
async function cancelIntake() {
  const live = S.runId && (S.phase === "working" || S.phase === "answer");
  closeIntake();
  if (!live) return;
  const id = S.runId;
  S.phase = "request"; S.runId = null; S.qQueue = []; S.curQ = null;
  if (S.es) S.es.close();
  clearInterval(S.timer);
  goHome();
  try { await post(`/api/runs/${id}/cancel`, {}); } catch { /* the run is gone already */ }
}
function closeIntake() { $("intake").classList.add("hidden"); window.speechSynthesis?.cancel(); if (listening) recog.stop(); }

function agentSay(text, options) {
  const d = document.createElement("div");
  d.className = "msg agent";
  d.textContent = text;
  if (options && options.length) {
    const c = document.createElement("div");
    c.className = "chips";
    options.forEach((o) => {
      const b = document.createElement("button");
      b.className = "chip"; b.textContent = o;
      b.onclick = () => { $("say").value = o; sendInput(); };
      c.appendChild(b);
    });
    d.appendChild(c);
  }
  $("chat").appendChild(d);
  $("chat").scrollTop = 1e9;
}
function userSay(text) { const d = document.createElement("div"); d.className = "msg user"; d.textContent = text; $("chat").appendChild(d); $("chat").scrollTop = 1e9; }
function noteSay(text) { const d = document.createElement("div"); d.className = "msg note"; d.textContent = text; $("chat").appendChild(d); $("chat").scrollTop = 1e9; }

async function sendInput() {
  const text = $("say").value.trim();
  if (!text) return;
  $("say").value = "";
  userSay(text);
  if (S.phase === "request") {
    S.phase = "working";
    noteSay("Reading your request…");
    await startRun(text);
  } else if (S.phase === "answer" && S.curQ) {
    S.answers[S.curQ.id] = text;
    nextQuestion();
  }
}

function askQuestions(payload) {
  S.phase = "answer";
  S.qQueue = [...payload.questions];
  S.answers = {};
  if (payload.round > 1) noteSay("That was not quite clear. One more try:");
  nextQuestion();
}
async function nextQuestion() {
  S.curQ = S.qQueue.shift() || null;
  if (S.curQ) {
    agentSay(S.curQ.question, S.curQ.options);
    speak(S.curQ.question, () => S.voice && recog && startListening());
    return;
  }
  S.phase = "working";
  noteSay("Thanks. Working on it…");
  await post(`/api/runs/${S.runId}/resume`, { value: S.answers });
  follow();
}

// ------------------------------------------------------------------ running
async function post(url, body) {
  const r = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  if (!r.ok) {
    const t = await r.text();
    let msg = t;
    try { msg = JSON.parse(t).detail || t; } catch { /* not JSON */ }
    throw new Error(msg);
  }
  return r.json();
}

async function startRun(text) {
  try {
    const { id } = await post("/api/runs", { request: text, auto_approve: $("autoApprove").checked });
    S.runId = id; S.idx = 0; S.data = null;
    $("steps").innerHTML = "";
    $("brief").innerHTML = "";
    $("progTitle").textContent = text;
    S.t0 = Date.now();
    clearInterval(S.timer);
    S.timer = setInterval(() => ($("progTime").textContent = `${Math.round((Date.now() - S.t0) / 1000)}s`), 1000);
    show("progress");
    follow();
  } catch (e) { noteSay("Could not start: " + e.message); S.phase = "request"; }
}

function follow() {
  if (S.es) S.es.close();
  S.es = new EventSource(`/api/runs/${S.runId}/events?start=${S.idx}`);
  S.es.onmessage = (m) => { S.idx += 1; onEvent(JSON.parse(m.data)); };
  S.es.onerror = () => { S.es.close(); };
}

const seenSteps = new Set();
function onEvent(ev) {
  if (ev.type === "node") {
    addStep(ev);
    if (["plan_search", "scout"].includes(ev.node) && !$("intake").classList.contains("hidden")) setTimeout(closeIntake, 600);
    if (ev.node === "compute_stats" && ev.stats) { S.data = { stats: ev.stats, brief: null, postings: {} }; show("progress+brief"); renderBrief(); }
  } else if (ev.type === "interrupt") {
    S.es.close();
    if (ev.payload.type === "clarify") {
      if ($("intake").classList.contains("hidden")) $("intake").classList.remove("hidden");
      askQuestions(ev.payload);
    } else if (ev.payload.type === "review_plan") {
      closeIntake();
      renderPlan(ev.payload.plan);
    }
  } else if (ev.type === "done") {
    S.es.close();
    clearInterval(S.timer);
    $("steps").querySelectorAll("li.live").forEach((l) => l.classList.remove("live"));
    openPast(S.runId).then(() => { show("progress+brief"); setTimeout(() => $("progress").classList.add("hidden"), 2500); });
  } else if (ev.type === "cancelled") {
    S.es.close();
    clearInterval(S.timer);
    goHome();
  } else if (ev.type === "error") {
    S.es.close();
    clearInterval(S.timer);
    addStep({ label: "Something went wrong", detail: [ev.message] });
  }
}

function addStep(ev) {
  const steps = $("steps");
  steps.querySelectorAll("li.live").forEach((l) => l.classList.remove("live"));
  const key = ev.node === "extract_batch" ? "extract" : null;
  let li = key && steps.querySelector(`li[data-k="${key}"]`);
  if (li) {
    const n = Number(li.dataset.n) + 1; li.dataset.n = n;
    li.querySelector(".d").textContent = `${n} batches read in parallel`;
  } else {
    li = document.createElement("li");
    if (key) { li.dataset.k = key; li.dataset.n = 1; }
    li.innerHTML = `${esc(ev.label)}<span class="d">${(ev.detail || []).map(esc).join("<br>")}</span>`;
    steps.appendChild(li);
  }
  li.classList.add("live");
}

// ------------------------------------------------------------------ plan review (pause #2)
function renderPlan(p) {
  const c = $("planCard");
  c.classList.remove("hidden");
  c.innerHTML = `
    <h3>Check the search plan</h3>
    <div class="muted">Nothing has been fetched yet. Edit anything, then approve.</div>
    <div class="field"><label>Job titles</label><input id="pTitles" value="${esc(p.title_variants.join(", "))}"></div>
    <div class="field"><label>Where</label><input id="pWhere" value="${esc(p.where)}" placeholder="whole country"></div>
    <div class="field"><label>Radius (km)</label><input id="pDist" type="number" min="0" max="200" value="${p.distance_km}"></div>
    <div class="field"><label>Posted in last (days)</label><input id="pDays" type="number" min="1" max="90" value="${p.max_days_old}"></div>
    <div class="actions-row"><button class="btn primary" id="pGo">Approve and search</button></div>`;
  $("pGo").onclick = async () => {
    const edit = {
      title_variants: $("pTitles").value.split(",").map((s) => s.trim()).filter(Boolean).slice(0, 5),
      where: $("pWhere").value.trim(),
      distance_km: Number($("pDist").value),
      max_days_old: Number($("pDays").value),
    };
    const changed = JSON.stringify(edit) !== JSON.stringify({ title_variants: p.title_variants, where: p.where, distance_km: p.distance_km, max_days_old: p.max_days_old });
    c.classList.add("hidden");
    await post(`/api/runs/${S.runId}/resume`, { value: changed ? { action: "edit", plan: edit } : { action: "approve" } });
    follow();
  };
}

// ------------------------------------------------------------------ brief (dashboard layout)
// Rounds halves to even, like the server, so the same share never shows as 12% in one place and 13% in another.
const pct = (x) => { const v = x * 100; let r = Math.round(v); if (Math.abs(v % 1) === 0.5 && r % 2) r -= 1; return `${r}%`; };
const LEVELS = ["intern", "junior", "mid", "senior", "lead", "unspecified"];
const MODES = ["onsite", "hybrid", "remote", "unspecified"];
const KINDS = ["Permanent", "Contract", "Part-time", "Not stated"];
const MODE_NAME = { remote: "Remote", hybrid: "Hybrid", onsite: "In the office", unspecified: "Not stated" };
const LEVEL_NAME = { intern: "Intern", junior: "Junior", mid: "Mid-level", senior: "Senior", lead: "Lead", unspecified: "Not stated" };
// Where the salaries behind the pay figures came from (same words as the brief's note).
function paySource(p) {
  const out = [];
  if (p.n_extra) out.push(`${p.n_disclosed - p.n_extra} salaries from the matching job ads and ${p.n_extra} from an extra search for ads that show a salary (last ${p.window_days} days).`);
  if (p.n_capped) out.push(`At most ${p.company_cap} salaries per company are counted (${p.n_capped} left out).`);
  return out.join(" ");
}
const KIND_NAME = { Permanent: "Permanent", Contract: "Contract", "Part-time": "Part-time", "Not stated": "Not stated" };
const RAMP = ["var(--d1)", "var(--d2)", "var(--d3)", "var(--d4)"];
const SOFT = new Set(["communication", "customer service", "stakeholder management", "teamwork", "problem solving", "leadership", "time management", "attention to detail"]);
const VERDICT = {
  "Favourable": { color: "var(--good)", word: "Easy to fill", short: "Easy", score: 1 },
  "Competitive": { color: "var(--warn)", word: "Competitive", short: "Competitive", score: 2 },
  "Hard to fill": { color: "var(--bad)", word: "Hard to fill", short: "Hard", score: 3 },
};
const CONF_HELP = { High: "High confidence: based on 30 or more job ads that agree with each other.", Medium: "Medium confidence: based on 10 or more job ads.", Low: "Low confidence: fewer than 10 job ads, or they disagree a lot. Treat as a rough guide." };
const cap = (s) => s.charAt(0).toUpperCase() + s.slice(1);
const I = (d) => `<svg viewBox="0 0 16 16" aria-hidden="true"><path d="${d}" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/></svg>`;
const NAV = [
  ["overview", "Overview", "M2 2h5v5H2zM9 2h5v5H9zM2 9h5v5H2zM9 9h5v5H9z"],
  ["difficulty", "Hiring difficulty", "M2 12a6 6 0 0 1 12 0M8 12l3-4"],
  ["pay", "Pay", "M8 2v12M11 4.5H6.5a2 2 0 0 0 0 4h3a2 2 0 0 1 0 4H5"],
  ["paymore", "Who pays more", "M2 12l4-4 3 3 5-6M10 5h4v4"],
  ["market", "Wider market", "M2 13l3-4 3 2 3-5 3 3M2 2v12h12"],
  ["skills", "Skills", "M3 13V8M8 13V3M13 13V6"],
  ["competitors", "Competitors", "M2 14V6h4v8M6 14V2h4v12M10 14V8h4v6"],
  ["perks", "Benefits & experience", "M3 7h10v7H3zM2 4h12v3H2zM8 4v10"],
  ["locations", "Locations", "M8 14s5-4.5 5-8A5 5 0 0 0 3 6c0 3.5 5 8 5 8zM8 7.5a1.5 1.5 0 1 0 0-.01"],
  ["actions", "What to do", "M3 8l3 3 7-7"],
  ["jobad", "Job ad kit", "M4 2h6l3 3v9H4zM6 8h5M6 11h5"],
  ["sources", "Data sources", "M3 4c0-1 2.2-2 5-2s5 1 5 2-2.2 2-5 2-5-1-5-2zM3 4v8c0 1 2.2 2 5 2s5-1 5-2V4M3 8c0 1 2.2 2 5 2s5-1 5-2"],
  ["method", "How it was made", "M8 14A6 6 0 1 0 8 2a6 6 0 0 0 0 12zM8 7v4M8 5v.01"],
];

// The wider market: trend of job ads (Indeed Hiring Lab), official pay (BLS), tools in demand (O*NET), developers (GitHub)
// Logo: three rising bars (the market) with a hull-red pennant on the tallest (the scout got there first)
const LOGO = '<svg viewBox="0 0 32 32" fill="currentColor" aria-hidden="true"><rect x="2" y="20" width="7" height="10"/><rect x="12" y="14" width="7" height="16"/><rect x="22" y="8" width="7" height="22"/><rect x="22" y="1" width="2" height="7"/><path d="M24 1h7l-2.4 3L31 7h-7z" fill="#d6342b"/></svg>';
const SERIES_COLOR = ["#d6342b", "#2f78a8", "#a8861a"]; // Harbour series, colour-blind checked: hull red = this job, harbour blue, brass
function trendChart(trends) {
  // Lines live in a stretchable SVG (non-scaling strokes); every label and dot is HTML at a fixed size,
  // so the chart reads the same at 400px and at 1500px wide.
  const pts = trends.map((t) => t.points);
  const vals = pts.flat().map((p) => p.value);
  const showBase = Math.max(...vals) >= 85; // Feb 2020 = 100 only when the lines come near it
  const all = showBase ? vals.concat([100]) : vals;
  const step = 10, lo = Math.floor(Math.min(...all) / step) * step, hi = Math.ceil(Math.max(...all) / step) * step;
  const n = Math.max(...pts.map((p) => p.length));
  const xp = (i) => (i / Math.max(1, n - 1)) * 100; // % across the plot
  const yp = (v) => (1 - (v - lo) / Math.max(1, hi - lo)) * 100; // % down the plot
  const ticks = []; for (let v = lo; v <= hi; v += (hi - lo) > 40 ? 20 : 10) ticks.push(v);
  const grid = ticks.map((v) => `<line x1="0" x2="1000" y1="${yp(v) * 10}" y2="${yp(v) * 10}" class="g"/>`).join("");
  const ylab = ticks.map((v) => `<span class="ty" style="top:${yp(v)}%">${v}</span>`).join("");
  const base = showBase ? `<line x1="0" x2="1000" y1="${yp(100) * 10}" y2="${yp(100) * 10}" class="b"/>` : "";
  const baseLab = `<span class="tb" style="top:${showBase ? yp(100) : 0}%">${showBase ? "Feb 2020 = 100" : "Index: Feb 2020 = 100"}</span>`;
  const lines = pts.map((p, k) => `<polyline points="${p.map((q, i) => `${xp(i + n - p.length) * 10},${yp(q.value) * 10}`).join(" ")}" fill="none" stroke="${SERIES_COLOR[k]}" stroke-width="${k === 0 ? 2.5 : 1.75}" stroke-linejoin="round" stroke-linecap="round" vector-effect="non-scaling-stroke"/>`).reverse().join("");
  const ref = pts[0];
  const months = ref.map((q, i) => [q.date, i]).filter(([d], i) => i === 0 || d.slice(5, 7) !== ref[i - 1].date.slice(5, 7)).filter((_, k, a) => k % 3 === 0 || k === a.length - 1);
  const xl = months.map(([d, i], k, a) => `<span class="tx${k === 0 ? " first" : k === a.length - 1 ? " last" : ""}" style="left:${xp(i + n - ref.length)}%">${new Date(d).toLocaleString("en", { month: "short" })}</span>`).join("");
  const hit = ref.map((q, i) => `<rect x="${(xp(i + n - ref.length) - 50 / n) * 10}" y="0" width="${1000 / n}" height="1000" fill="transparent" data-tip="Week of ${esc(q.date)}: ${trends.map((t) => { const v = t.points.find((z) => z.date === q.date); return v ? `${t.name.replace(/ job ads in /, " in ")} ${v.value}` : ""; }).filter(Boolean).join(" · ")}"/>`).join("");
  const dots = pts.map((p, k) => p.length ? `<i class="td" style="left:100%;top:${yp(p[p.length - 1].value)}%;background:${SERIES_COLOR[k]}"></i>` : "").join("");
  const legend = trends.map((t, k) => `<span><i style="background:${SERIES_COLOR[k]}"></i>${esc(t.name)}</span>`).join("");
  return `<div class="tchart" role="img" aria-label="Job ads over the last 12 months, index where February 2020 = 100">
      <div class="tplot"><svg viewBox="0 0 1000 1000" preserveAspectRatio="none">${grid}${base}${lines}${hit}</svg>${dots}${baseLab}</div>
      <div class="tylab">${ylab}</div><div class="txlab">${xl}</div></div><div class="legend">${legend}</div>`;
}
function rangeRows(rows) {
  const lo = Math.min(...rows.map((r) => r.p25 ?? r.median)) * 0.9, hi = Math.max(...rows.map((r) => r.p75 ?? r.median)) * 1.05;
  const pos = (v) => ((v - lo) / (hi - lo)) * 100;
  return `<div class="ranges">${rows.map((r) => `<button class="range-row" ${r.stat ? `data-stat="${esc(r.stat)}"` : ""} data-tip="${esc(r.tip)}">
      <span class="range-name">${esc(r.name)}${r.note ? `<small>${esc(r.note)}</small>` : ""}</span>
      <span class="range-track">${r.p25 != null && r.p75 != null ? `<span class="range-bar ${r.mine ? "mine" : ""}" style="left:${pos(r.p25)}%;width:${pos(r.p75) - pos(r.p25)}%"></span>` : ""}<span class="range-mid" style="left:${pos(r.median)}%"></span></span>
      <span class="range-val">${esc(r.label)}</span></button>`).join("")}</div>
    <div class="legend"><span><i style="background:var(--d1)"></i>Middle half of salaries (25th to 75th percentile)</span><span><i style="background:var(--d4);width:3px"></i>Median</span></div>`;
}
function renderMarket(st, b, s, has, payOk, R) {
  const mk = (b && b.market) || st.market;
  if (!mk) return "";
  const tr = mk.trends || [], op = mk.official_pay || [], gh = mk.talent_pool, on = mk.tech_skills;
  const panels = [];
  if (tr.length) {
    const t = tr[0], ch = t.change_12m;
    const sub = ch == null ? esc(t.name) : `${esc(t.name)} are <b>${ch >= 0 ? "up" : "down"} ${Math.abs(ch)}%</b> on a year ago.`;
    const stat = (k, label, v) => v == null ? "" : `<button data-stat="${k}">${label}<b>${v >= 0 ? "+" : "−"}${Math.abs(v)}%</b></button>`;
    panels.push(panel("market", "Job ads over time", sub, trendChart(tr.filter((x) => x.points.length)) + `<div class="ministats">${stat("ext:trend_3m", "Last 3 months", t.change_3m)}${stat("ext:trend_12m", "Last 12 months", ch)}<button data-stat="ext:trend_index" data-tip="Job ads now compared with February 2020, before the pandemic">Since Feb 2020<b>${t.latest >= 100 ? "+" : "−"}${Math.abs(Math.round(t.latest - 100))}%</b></button></div>
      <div class="legend">Indeed Hiring Lab, week of ${esc(t.latest_date)}. National figures for this kind of job, not only this city.</div>`, "Indeed Hiring Lab"));
  }
  if (op.length) {
    const rows = [];
    if (payOk && st.pay.currency === "USD") rows.push({ name: "Job ads here", note: `${st.pay.n_disclosed} ads with a salary`, p25: st.pay.p25, median: st.pay.median, p75: st.pay.p75, label: s.pay_median.display, mine: true, stat: "pay_median", tip: `Job ads: typical ${s.pay_median.display}, middle half ${s.pay_p25.display} – ${s.pay_p75.display}` });
    op.forEach((o, i) => rows.push({ name: o.area, note: `${o.year} · ${o.employment ? o.employment.toLocaleString() + " employed" : "official"}`, p25: o.p25, median: o.median, p75: o.p75, label: money(o.median), stat: i === 0 ? "ext:official_median" : "", tip: `${o.occupation}, ${o.area} (${o.year}): median ${money(o.median)}${o.p25 ? `, middle half ${money(o.p25)} – ${money(o.p75)}` : ""}` }));
    const gap = s["ext:ads_vs_official"];
    const sub = gap ? `Job ads here pay <b>${esc(gap.display)}</b> compared with the official median for ${esc(op[0].area)}.` : `Official pay for ${esc(op[0].occupation)}.`;
    panels.push(panel(tr.length ? "" : "market", "Official pay vs the job ads", sub, rangeRows(rows) + `<div class="legend">US Bureau of Labor Statistics (OEWS ${esc(op[0].year)}), occupation ${esc(op[0].occupation)} (SOC ${esc(op[0].soc)}). Official pay is a year or more behind the job ads.</div>`, "BLS"));
  }
  if (on && on.skills && on.skills.length) {
    const rowsO = on.skills.filter((x) => x.share != null).slice(0, 8);
    R.onet = rowsO.map((x) => ({ name: x.name, value: (x.share || 0) / 100, label: `${x.share}%`, tip: `${x.name}: in ${x.share}% of US job ads for ${on.occupation}${x.hot ? " (a fast-growing tool)" : ""}`, stat: `ext:onet_${x.name.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_|_$/g, "")}`, cls: x.hot ? "f-d3" : "f-d1", tag: x.hot ? "Hot" : "", tagCls: "blue" }));
    panels.push(panel(panels.length ? "" : "market", "Tools asked for across the US", `What US job ads for ${esc(on.occupation)} ask for, from O*NET.`, hbars(R.onet, "onet"), "Share of ads"));
  }
  if (gh) {
    const maxL = Math.max(...gh.by_language.map((x) => x.count), 1);
    R.gh = gh.by_language.map((x) => ({ name: x.title, value: x.count / maxL, label: x.count.toLocaleString(), tip: `${x.count.toLocaleString()} GitHub users in ${gh.location} mostly code in ${x.title}`, stat: x.stat_id, cls: "f-d2" }));
    panels.push(panel(panels.length ? "" : "market", "Developers in the area", `A rough sign of the local pool, from GitHub. Not everyone is looking for a job.`,
      `<button class="bignum" data-stat="ext:gh_total"><b>${gh.total.toLocaleString()}</b><span>GitHub users list ${esc(gh.location)} as their location</span></button>` + (R.gh.length ? hbars(R.gh, "gh") : ""), "GitHub"));
  }
  if (!panels.length) {
    const why = (mk.sources || []).filter((x) => x.kind === "market data").map((x) => `<li><b>${esc(x.label)}</b>: ${esc(x.what.toLowerCase())} · <span class="muted">${esc(x.status)}</span></li>`).join("");
    return `<div class="row">${panel("market", "Wider market", "No public market data covers this job and place yet, so the brief uses the job ads alone.", `<ul class="plain">${why}</ul>`)}</div>`;
  }
  let out = "";
  for (let i = 0; i < panels.length; i += 2) out += `<div class="row ${panels[i + 1] ? "r-2" : ""}">${panels[i]}${panels[i + 1] || ""}</div>`;
  return out;
}

// ------------------------------------------------------------------ client budget: where does it sit among real offers?
const CUR_SYM = { USD: "$", GBP: "£", EUR: "€", CAD: "C$", AUD: "A$", INR: "₹" };
function parseBudget(v) {
  const t = String(v || "").toLowerCase().replace(/[, ]/g, "");
  const m = t.match(/^[^\d]*(\d+(?:\.\d+)?)(k|l|lakh|lac)?/);
  if (!m) return null;
  let n = parseFloat(m[1]);
  if (m[2] === "k") n *= 1e3; else if (m[2]) n *= 1e5;
  return n > 0 ? n : null;
}
function budgetVerdict(n) {
  const st = S.data.stats, pts = st.pay_points || [];
  if (!n || pts.length < 5) return null;
  const below = pts.filter((v) => v < n).length, share = below / pts.length;
  const pctl = Math.round(share * 100);
  const word = n < st.pay.p25 ? ["low", "var(--bad-ink)", "Below most offers: expect few strong candidates unless the role has other pulls."]
    : n < st.pay.median ? ["below typical", "var(--warn-ink, #7a5114)", "Inside the usual range but under the typical offer: workable, with a strong pitch."]
    : n <= st.pay.p75 ? ["competitive", "var(--good-ink)", "At or above the typical offer: competitive."]
    : ["strong", "var(--good-ink)", "Above 3 out of 4 offers: a strong position."];
  return { n, pctl, below, total: pts.length, word: word[0], color: word[1], text: `${money(n)} is more than ${pctl}% of offers (${below} of ${pts.length} ads with a salary). ${word[2]}` };
}
function renderBudget() {
  const inp = $("budgetIn"), out = $("budgetOut");
  if (!inp) return;
  const v = budgetVerdict(parseBudget(inp.value));
  S.budget = inp.value.trim();
  out.innerHTML = v ? `<b style="color:${v.color}">${esc(cap(v.word))}.</b> ${esc(v.text)}` : `<span class="muted">Type the budget to see where it sits among the ${(S.data.stats.pay_points || []).length} offers.</span>`;
}

function money(v) {
  const c = (S.data && S.data.stats.pay.currency) || "";
  if (c === "INR") return `₹${(v / 1e5).toFixed(1)}L`;
  const sym = { USD: "$", GBP: "£", EUR: "€", CAD: "C$", AUD: "A$" }[c] || "";
  return v >= 1000 ? `${sym}${Math.round(v / 1000)}k` : `${sym}${Math.round(v)}`;
}
function panel(id, title, sub, body, aside = "", extra = "") {
  return `<section class="panel-c" ${id ? `id="${id}"` : ""} ${extra}><div class="p-head"><div><h2 class="p-title">${esc(title)}</h2>${sub ? `<div class="p-sub">${sub}</div>` : ""}</div>${aside ? `<div class="p-aside">${aside}</div>` : ""}</div>${body}</section>`;
}
function hbars(rows, group) {
  return `<div class="hbars">` + rows.map((r, i) => `
    <button class="hbar ${r.tag ? "with-tag" : ""}" data-g="${group}" data-row="${i}" data-tip="${esc(r.tip)}">
      <span class="hbar-name">${esc(r.name)}</span>
      <span class="hbar-track"><span class="hbar-fill ${r.cls || ""}" style="width:${Math.max(1, r.value * 100)}%"></span></span>
      <span class="hbar-val">${esc(r.label)}</span>${r.tag ? `<span class="tag ${r.tagCls || ""}">${esc(r.tag)}</span>` : ""}
    </button>`).join("") + `</div>`;
}
function sparkline(buckets) {
  if (!buckets || buckets.length < 2) return "";
  const max = Math.max(...buckets.map((b) => b.count), 1), w = 100, h = 24, n = buckets.length;
  const pts = buckets.map((b, i) => `${(i / (n - 1)) * w},${h - 3 - (b.count / max) * (h - 6)}`);
  const last = pts[pts.length - 1].split(",");
  return `<svg class="spark" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none" aria-hidden="true">
    <polyline points="${pts.join(" ")}" fill="none" stroke="var(--rest)" stroke-width="2" vector-effect="non-scaling-stroke" stroke-linejoin="round" stroke-linecap="round"/>
    <circle cx="${last[0]}" cy="${last[1]}" r="3.5" fill="var(--d3)" stroke="#fff" stroke-width="2" vector-effect="non-scaling-stroke"/></svg>`;
}
function segBar(name, mix, order, names, none = "unspecified") {
  const total = Object.values(mix || {}).reduce((a, b) => a + b, 0);
  if (!total) return "";
  const keys = order.filter((k) => mix[k]);
  const known = keys.filter((k) => k !== none);
  const color = (k) => (k === none ? "var(--line)" : RAMP[known.length <= 1 ? 2 : Math.round((known.indexOf(k) / (known.length - 1)) * 3)]);
  const blocks = keys.map((k) => {
    const share = mix[k] / total, c = color(k);
    return `<button style="flex:${mix[k]};background:${c}" class="${c === "var(--d3)" || c === "var(--d4)" || c === "var(--d2)" ? "on-dark" : "on-light"}" data-tip="${esc(names[k])}: ${mix[k]} job ads (${pct(share)})">${share >= 0.1 ? pct(share) : ""}</button>`;
  }).join("");
  const legend = keys.map((k) => `<span><i style="background:${color(k)}"></i>${esc(names[k])}</span>`).join("");
  return `<div class="seg-row"><div class="seg-name">${esc(name)}</div><div class="seg">${blocks}</div><div class="legend">${legend}</div></div>`;
}
function confMeter(c) {
  const k = { High: 3, Medium: 2, Low: 1 }[c] || 1;
  return `<span class="conf" data-tip="${esc(CONF_HELP[c] || "")}"><span>${[1, 2, 3].map((i) => `<i class="${i <= k ? "on" : ""}"></i>`).join("")}</span>${esc(c)}</span>`;
}
function topKey(mix, skip = "unspecified") {
  const e = Object.entries(mix || {}).filter(([k]) => k !== skip).sort((a, b) => b[1] - a[1]);
  const total = e.reduce((a, [, v]) => a + v, 0);
  return e.length ? { key: e[0][0], share: e[0][1] / (total || 1) } : null;
}

function renderBrief() {
  const { brief: b, stats: st } = S.data;
  const s = st.stats;
  const role = b ? b.role : $("progTitle").textContent;
  const R = {}; // row data per bar group, for click-through
  const thin = st.relevant < 30;
  const V = VERDICT[st.outlook] || VERDICT.Competitive;
  const ORDER = ["Favourable", "Competitive", "Hard to fill"];
  const oi = ORDER.indexOf(st.outlook);
  const has = (id) => s[id] && s[id].display;
  const payOk = st.pay.n_disclosed >= 5 && has("pay_median");
  // The level the recruiter is hiring for: lead with its pay when 10+ salaries back it.
  const tl = st.target_level, tlName = tl ? (LEVEL_NAME[tl] || cap(tl)) : "";
  const tlOk = !!(tl && s[`pay_median:${tl}`] && s[`pay_p25:${tl}`] && s[`pay_p75:${tl}`] && s[`pay_median:${tl}`].n >= 10);
  const paySrc = payOk ? paySource(st.pay) : "";
  const date = new Date(b ? b.generated_at : Date.now()).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
  const offline = b ? /SAMPLE/i.test(b.run_notes.data_source) : S.offline;
  const wk = st.weekly || [];
  // Big market: we read only the newest ads, so weekly bars come from the job board's own counts (or are not shown).
  const big = st.covered_days != null;
  const bigNote = big ? `We read the newest ${st.fetched.toLocaleString()}${st.ads_available ? ` of about ${st.ads_available.toLocaleString()}` : ""} job ads (they reach back ${st.covered_days} day${st.covered_days === 1 ? "" : "s"}).` : "";
  const wkSrc = st.weekly_source === "board" ? ` Counts from Adzuna for “${st.weekly_query}”: all ads with that title, not checked one by one.` : "";
  let wkDelta = null;
  if (wk.length >= 3) {
    const prev = wk.slice(0, -1).reduce((a, w) => a + w.count, 0) / (wk.length - 1), last = wk[wk.length - 1].count;
    if (prev) wkDelta = (last - prev) / prev;
  }

  // ---------- header + filters
  let html = `<div class="dash-head" id="overview">
      <div class="title"><div class="crumb">Hiring market dashboard · updated ${esc(date)}</div>
        <h1>${esc(role)}${b ? ` · ${esc(b.location)}` : ""}</h1>${tl ? `<div class="crumb">Hiring at ${esc(tlName.toLowerCase())} level</div>` : ""}</div>
      <div class="filters">
        <span class="filter">Period <b>${has("window_days") ? `Last ${esc(s.window_days.display)}` : "–"}</b></span>
      </div>
      ${b ? `<div class="tools">
        <button class="btn" id="shareBtn">${I("M8 2v8M5 7l3 3 3-3M3 13h10")}Share / export</button>
        <button class="btn primary" id="presentBtn">${I("M2 3h12v8H2zM8 11v3M5 14h6")}Present</button></div>` : ""}
    </div>`;
  if (thin) html += `<div class="flag">${st.relevant ? `<b>Limited data.</b> Only ${st.relevant} matching job ads were found` : `<b>No matching job ads.</b> None were found`}${b && b.run_notes.broaden_steps.length ? `, even after widening the search ${b.run_notes.broaden_steps.length} times` : ""}. Treat the numbers as a rough guide.</div>`;
  else if (st.pay.share_disclosed < 0.5 && st.pay.n_disclosed >= 5) html += `<div class="flag"><span><b>About the pay numbers:</b> only ${pct(st.pay.share_disclosed)} of job ads show a salary, so ${st.pay.n_extra ? `we also searched for ads that do. Pay figures come from ${st.pay.n_disclosed} salaries (${st.pay.n_extra} from that extra search, last ${st.pay.window_days} days).` : `pay figures come from those ${st.pay.n_disclosed} ads.`}</span></div>`;
  if (tl && !tlOk && payOk) html += `<div class="flag"><span><b>${esc(tlName)} pay:</b> only ${st.target_level_n} salaries are for ${esc(tlName.toLowerCase())} roles, too few for their own range. Pay figures below cover all levels.</span></div>`;

  // ---------- KPI strip
  const kpi = (id, label, value, note, extra = "", style = "") => `<button class="kpi" ${id ? `data-stat="${esc(id)}"` : ""}><span class="kpi-label">${esc(label)}</span><span class="kpi-value" style="${style}">${value}</span><span class="kpi-note">${note}</span>${extra}</button>`;
  const deltaTxt = wkDelta == null ? "" : `<span class="delta" style="color:${wkDelta >= 0 ? "var(--good-ink)" : "var(--bad-ink)"}">${wkDelta >= 0 ? "▲" : "▼"} ${Math.abs(Math.round(wkDelta * 100))}%</span> new ads vs usual week`;
  html += `<div class="kpis">
    ${kpi("relevant_postings", "Open job ads", st.relevant, deltaTxt || (has("fresh_7d_share") ? `${esc(s.fresh_7d_share.display)} posted this week` : ""), sparkline(wk))}
    ${kpi("distinct_employers", "Companies hiring", has("distinct_employers") ? esc(s.distinct_employers.display) : "0", has("top5_employer_share") ? `Top 5 post ${esc(s.top5_employer_share.display)} of ads` : "")}
    ${tlOk ? kpi(`pay_median:${tl}`, `Typical pay, ${tlName.toLowerCase()}`, esc(s[`pay_median:${tl}`].display), `Usual range ${esc(s[`pay_p25:${tl}`].display)} – ${esc(s[`pay_p75:${tl}`].display)} · all levels ${esc(s.pay_median.display)}`)
      : kpi(payOk ? "pay_median" : "", "Typical yearly pay", payOk ? esc(s.pay_median.display) : "–", payOk ? `Usual range ${esc(s.pay_p25.display)} – ${esc(s.pay_p75.display)}` : "Too few ads show a salary")}
    ${kpi("pay_disclosed_share", "Ads that show salary", has("pay_disclosed_share") ? esc(s.pay_disclosed_share.display) : "–", `${st.pay.n_in_sample ?? st.pay.n_disclosed} of ${st.relevant} job ads`, `<div class="meterbar"><span style="width:${st.pay.share_disclosed * 100}%"></span></div>`)}
    ${kpi(has("median_age_days") ? "median_age_days" : "", "Typical ad age", has("median_age_days") ? esc(s.median_age_days.display) : "–", has("median_age_days") ? "Half the ads are newer than this" : big ? "Not shown: we read only the newest ads" : "The job ads have no dates")}
    <a class="kpi" href="#difficulty" style="text-decoration:none;color:inherit"><span class="kpi-label">Hiring difficulty</span><span class="kpi-value" style="display:flex;align-items:center;gap:8px;font-size:clamp(17px,1.5vw,22px);white-space:nowrap"><i class="dot" style="background:${V.color}"></i>${esc(V.short)}</span><span class="kpi-note">${V.score} of 3 on our scale · see why</span></a>
  </div>`;

  // ---------- difficulty + demand
  const signals = b ? b.hiring_outlook.signals : st.outlook_signals;
  const drivers = signals.map((x) => `<div class="driver" data-tip="${esc(x.why)}"><div><div class="driver-name">${esc(x.name)} <span>· ${esc(x.value)}</span></div><div class="driver-why">${esc(x.why)}</div></div>
      <span class="tag ${x.points > 0 ? "harder" : x.points < 0 ? "easier" : ""}">${x.points > 0 ? "Makes it harder" : x.points < 0 ? "Makes it easier" : "No effect"}</span></div>`).join("");
  const diffBody = `<div class="diff-top"><i class="dot" style="background:${V.color}"></i><span class="diff-word">${esc(V.word)}</span></div>
      <div class="scale">${ORDER.map((_, i) => `<span style="${i === oi ? `background:${V.color}` : ""}"></span>`).join("")}</div>
      <div class="scale-labels">${ORDER.map((o, i) => `<span class="${i === oi ? "on" : ""}">${esc(VERDICT[o].word)}</span>`).join("")}</div>
      <p class="summary">${b ? esc(b.summary) : "Writing the summary…"}</p>
      <div class="drivers">${drivers}</div>
      <div class="supply-note">${has("applicants_median")
        ? `The rating is mostly about demand. Applicants per ad (${esc(s.applicants_median.display)}) come from Reed only, so they are shown but not scored.`
        : "The rating is mostly about demand: job ads cannot show how many candidates are looking."}</div>`;
  let weekBody = `<div class="placeholder">${big ? `${esc(bigNote)} That is too short to show new ads per week.` : "The job ads have no dates."}</div>`;
  if (wk.length) {
    const max = Math.max(...wk.map((w) => w.count), 1);
    weekBody = `<div class="colchart" style="padding-top:4px"><div class="cols wide" style="height:190px;gap:14px">${wk.map((w, i) => `<button class="col ${i === wk.length - 1 ? "hi" : ""}" data-week="${i}" data-tip="Week starting ${esc(w.label)}: ${w.count} new job ads"><em>${w.count}</em><span style="height:${(w.count / max) * 80}%"></span></button>`).join("")}</div>
      <div class="col-labels" style="gap:14px">${wk.map((w, i) => `<span style="text-align:center">${wk.length <= 6 || (wk.length - 1 - i) % 2 === 0 ? esc(w.label) : ""}</span>`).join("")}</div></div>`;
  }
  const perm = s["job_type:permanent"], flex = s.flexible_share;
  const mini = [
    has("median_age_days") ? `<button data-stat="median_age_days">Typical ad age<b>${esc(s.median_age_days.display)}</b></button>` : "",
    perm ? `<button data-stat="job_type:permanent">Permanent jobs<b>${esc(perm.display)}</b></button>` : "",
    flex ? `<button data-stat="flexible_share" data-tip="Out of the ${flex.n} ads that say where people work">Remote or hybrid<b>${esc(flex.display)}</b></button>` : "",
    has("work_mode_stated_share") && s.work_mode_stated_share.value < 50 ? `<button data-stat="work_mode_stated_share" data-tip="Most ads do not say whether the job is remote, hybrid or in the office">Say where people work<b>${esc(s.work_mode_stated_share.display)}</b></button>` : "",
    has("fresh_7d_share") ? `<button data-stat="fresh_7d_share">Posted this week<b>${esc(s.fresh_7d_share.display)}</b></button>` : "",
    has("applicants_median") ? `<button data-stat="applicants_median" data-tip="How many people applied, from job boards that report it">People applying<b>${esc(s.applicants_median.display)}</b></button>` : "",
    has("reposted_share") ? `<button data-stat="reposted_share" data-tip="The same job posted again usually means it has not been filled yet">Posted more than once<b>${esc(s.reposted_share.display)}</b></button>` : "",
  ].join("");
  const trendTxt = wkDelta == null ? "How many new job ads go up each week." : wkDelta > 0.2 ? `New ads are rising: the latest week is ${Math.round(wkDelta * 100)}% above the usual week.` : wkDelta < -0.2 ? `New ads are slowing: the latest week is ${Math.round(-wkDelta * 100)}% below the usual week.` : "New ads are steady from week to week.";
  const trend = trendTxt + (big && wk.length ? ` ${bigNote}${wkSrc}` : "");
  html += `<div class="row r-57">${panel("difficulty", "How hard is this hire?", "Based on demand, competition, experience asked for and pay spread.", diffBody)}
    ${panel("demand", "New job ads each week", esc(trend), weekBody + (mini ? `<div class="ministats">${mini}</div>` : ""), "Latest week in navy")}</div>`;

  // ---------- pay
  const hist = st.pay_histogram || [];
  let histBody = `<div class="placeholder">Too few job ads show a salary to draw this.</div>`;
  if (hist.length >= 2 && payOk) {
    const max = Math.max(...hist.map((h) => h.count), 1);
    const lo = hist[0].lo, hi = hist[hist.length - 1].hi, at = (v) => ((v - lo) / (hi - lo)) * 100;
    const inMid = (h) => h.hi > st.pay.p25 && h.lo < st.pay.p75;
    const every = Math.ceil(hist.length / 6);
    histBody = `<div class="colchart"><div class="cols">
        ${hist.map((h, i) => `<button class="col ${inMid(h) ? "hi" : ""}" data-hist="${i}" data-tip="${esc(h.label)} a year: ${h.count} job ads"><span style="height:${(h.count / max) * 100}%"></span></button>`).join("")}
        <div class="refline" style="left:${at(st.pay.median)}%"><b>Typical ${esc(s.pay_median.display)}</b></div></div>
      <div class="col-labels">${hist.map((h, i) => `<span>${i % every === 0 ? esc(h.label.split("–")[0]) : ""}</span>`).join("")}</div></div>
      <div class="legend"><span><i style="background:var(--d3)"></i>Middle half of offers</span><span><i style="background:var(--rest)"></i>Lower or higher offers</span><span><i style="border-left:2px dashed var(--ink);width:0;height:10px;border-radius:0"></i>Typical offer</span></div>`;
  }
  const lv = st.pay_by_level || [];
  let lvBody = `<div class="placeholder">Fewer than 5 salaries at each experience level: too few to compare fairly.</div>`;
  let lvSub = "Typical yearly pay, by the experience level the ad asks for.";
  if (lv.length) {
    const max = Math.max(...lv.map((x) => x.median));
    R.lvl = lv.map((x, i) => ({ name: (LEVEL_NAME[x.level] || cap(x.level)) + (x.level === tl ? " (your level)" : ""), value: x.median / max, label: `${s[x.stat_id].display} · ${x.n} ads`, tip: `${LEVEL_NAME[x.level]}: typical pay ${s[x.stat_id].display}, from ${x.n} job ads with a salary`, stat: x.stat_id, cls: RAMP[Math.min(3, Math.round((i / Math.max(1, lv.length - 1)) * 3))].replace("var(--", "f-").replace(")", "") }));
    lvBody = hbars(R.lvl, "lvl") + `<div class="legend">Only levels with 5 or more ads that show a salary.</div>`;
    if (lv.length >= 2 && lv[0].median) lvSub = `A ${LEVEL_NAME[lv[lv.length - 1].level].toLowerCase()} earns about ${(lv[lv.length - 1].median / lv[0].median).toFixed(1)}× a ${LEVEL_NAME[lv[0].level].toLowerCase()}.`;
  }
  const payNotes = [st.pay.n_predicted_excluded ? `${st.pay.n_predicted_excluded} salary guesses added by the job site are not counted` : "", st.pay.hourly_converted + st.pay.monthly_converted ? `${st.pay.hourly_converted + st.pay.monthly_converted} hourly or monthly salaries changed to yearly` : ""].filter(Boolean).join(" · ");
  const pts = st.pay_points || [];
  if (payOk && pts.length >= 5) histBody += `<div class="budget"><label for="budgetIn">Check the client's budget</label><div class="budget-row"><span class="budget-cur">${esc(CUR_SYM[st.pay.currency] || st.pay.currency)}</span><input id="budgetIn" inputmode="numeric" placeholder="${esc(Math.round(st.pay.median).toLocaleString())}" value="${S.budget ? esc(S.budget) : ""}" aria-describedby="budgetOut"><span class="muted">a year</span></div><p id="budgetOut" class="budget-out" aria-live="polite"></p></div>`;
  html += `<div class="row r-75">${panel("pay", "What companies pay", payOk ? `Half of all offers fall between <b>${esc(s.pay_p25.display)}</b> and <b>${esc(s.pay_p75.display)}</b> a year, across all levels. From ${st.pay.n_disclosed} salaries.` : "Too few job ads show a salary to set a pay range.", histBody + (paySrc ? `<div class="legend" style="margin-top:8px">${esc(paySrc)}</div>` : "") + (payNotes ? `<div class="legend internal" style="margin-top:8px">${esc(payNotes)}.</div>` : ""), `Yearly, ${esc(st.pay.currency)}`)}
    ${panel("", "Pay by experience level", esc(lvSub), lvBody)}</div>`;

  // ---------- who pays more: skills and companies
  const boosts = (st.skill_pay || []).filter((x) => x.boost >= 0.05 && x.n_with >= 10).slice(0, 6);
  const maxB = Math.max(...boosts.map((x) => x.boost), 0.01);
  R.boost = boosts.map((x, i) => ({ name: x.skill, value: x.boost / maxB, label: s[x.stat_id].display, tip: `Ads asking for ${x.skill}: typical pay ${money(x.with_median)}. Ads without it: ${money(x.without_median)}. From ${x.n_with} + ${x.n_without} ads with a salary.`, stat: x.stat_id, cls: i === 0 ? "f-d3" : "f-d2" }));
  const boostBody = boosts.length ? hbars(R.boost, "boost") + `<div class="legend">Typical pay of ads that ask for the skill, compared with ads that do not. Only skills with 10+ salaried ads and a clear gap are shown.</div>`
    : `<div class="placeholder">No skill makes a clear difference to pay${payOk ? "" : " (too few ads show a salary)"}.</div>`;
  const tp = st.top_payers || [];
  const payersBody = tp.length ? `<table class="table"><thead><tr><th>#</th><th>Company</th><th class="n">Typical pay</th><th class="n">Ads</th><th style="width:30%">vs typical offer</th></tr></thead><tbody>
      ${tp.map((e, i) => { const d = payOk ? e.median / st.pay.median - 1 : null; return `<tr data-stat="${esc(e.stat_id)}" class="${i === 0 ? "top" : ""}" data-tip="${esc(e.company)}: typical pay ${esc(s[e.stat_id].display)} from ${e.n} ads with a salary"><td class="rank">${i + 1}</td><td>${esc(e.company)}</td><td class="n">${esc(s[e.stat_id].display)}</td><td class="n" style="font-weight:400;color:var(--muted)">${e.n}</td><td>${d == null ? "" : `<span class="tag ${d >= 0 ? "blue" : ""}">${d >= 0 ? "+" : "−"}${Math.abs(Math.round(d * 100))}%</span>`}</td></tr>`; }).join("")}</tbody></table>
      <div class="legend">Employers with 3 or more ads that show a salary. Recruitment agencies are left out.</div>`
    : `<div class="placeholder">No employer has 3 or more ads that show a salary, so there is no fair comparison. Recruitment agencies are left out.</div>`;
  html += `<div class="row r-2">${panel("paymore", "Skills that pay more", boosts.length ? `Ads asking for ${esc(boosts[0].skill)} pay ${esc(s[boosts[0].stat_id].display)} more than ads that do not.` : "Which skills raise the pay.", boostBody, "Pay difference")}
    ${panel("", "Employers that pay the most", tp.length ? `${esc(tp[0].company)} pays the most: typically ${esc(s[tp[0].stat_id].display)} a year.` : "Typical pay by employer.", payersBody)}</div>`;

  // ---------- wider market: public data around the job ads
  html += renderMarket(st, b, s, has, payOk, R);

  // ---------- skills + competitors
  const sk = st.skills.slice(0, 10);
  const TIER = { "must-have": ["Must-have", "blue", "f-d4"], common: ["Often asked", "", "f-d2"], differentiator: ["Nice to have", "", "f-d1"] };
  R.skill = sk.map((k) => { const t = TIER[k.tier || "differentiator"]; return { name: k.skill, value: k.share, label: s[k.stat_id].display, tip: k.niche ? `${k.skill}: only in ads for a specialist version of this job (it is in their job title), so not suggested for your ad` : `${k.skill}: asked for in ${k.count} job ads`, stat: k.stat_id, cls: k.niche ? "f-rest" : t[2], tag: k.niche ? "Specialist" : t[0], tagCls: k.niche ? "" : t[1] }; });
  const lead = [...sk].filter((k) => !k.niche).sort((a, b2) => SOFT.has(a.skill.toLowerCase()) - SOFT.has(b2.skill.toLowerCase()) || b2.share - a.share)[0];
  const emp = st.employers.slice(0, 8);
  const t5 = has("top5_employer_share") ? s.top5_employer_share : null;
  const empBody = emp.length ? `<table class="table"><thead><tr><th>#</th><th>Company</th><th class="n">Job ads</th><th style="width:34%">Share of all ads</th></tr></thead><tbody>
      ${emp.map((e, i) => `<tr data-stat="${esc(e.stat_id)}" class="${i === 0 ? "top" : ""}" data-tip="${esc(e.company)}: ${e.count} of ${st.relevant} job ads"><td class="rank">${i + 1}</td><td>${esc(e.company)}${e.agency ? ` <span class="tag" data-tip="A recruitment agency posting for a client, not an employer you compete with directly">Agency</span>` : ""}</td><td class="n">${e.count}</td><td><div class="bar"><span style="width:${(e.count / emp[0].count) * 100}%"></span></div></td></tr>`).join("")}</tbody></table>
      ${t5 ? `<div class="seg-row" style="margin-top:16px"><div class="seg-name">The 5 busiest companies vs everyone else</div><div class="seg"><button style="flex:${t5.value};background:var(--d3)" class="on-dark" data-stat="top5_employer_share" data-tip="The 5 busiest companies: ${t5.display} of ads">${t5.display}</button><button style="flex:${100 - t5.value};background:var(--line)" class="on-light" data-tip="All other companies: ${100 - Math.round(t5.value)}% of ads">${100 - Math.round(t5.value)}%</button></div></div>` : ""}`
    : `<div class="placeholder">No company names in the job ads.</div>`;
  html += `<div class="row r-2">${panel("skills", "Skills companies ask for", lead ? `${esc(lead.skill)} is asked for in ${esc(s[lead.stat_id].display)} of job ads.` : "Share of job ads that name each skill.", sk.length ? hbars(R.skill, "skill") : `<div class="placeholder">No skills were found in the job ads.</div>`, "Share of ads")}
    ${panel("competitors", "Who you are competing with", t5 ? `${has("distinct_employers") ? s.distinct_employers.display : ""} companies are hiring. ${t5.value < 35 ? `The top 5 post only ${t5.display} of ads, so no one dominates.` : `The top 5 post ${t5.display} of ads, so a few companies dominate.`}${st.n_agencies ? ` ${esc(s.agency_share.display)} of ads come from ${st.n_agencies} recruitment ${st.n_agencies === 1 ? "agency" : "agencies"}.` : ""}` : "Companies posting the most job ads.", empBody)}</div>`;

  // ---------- benefits and experience
  const pk = (st.perks || []).slice(0, 8);
  R.perk = pk.map((p, i) => ({ name: p.title, value: (s[p.stat_id].value || 0) / 100, label: s[p.stat_id].display, tip: `${p.title}: offered in ${p.count} job ads`, stat: p.stat_id, cls: i < 3 ? "f-d3" : "f-d1" }));
  const perkBody = pk.length ? hbars(R.perk, "perk") + (has("no_perks_share") ? `<div class="legend">${esc(s.no_perks_share.display)} of ads name no benefits at all.</div>` : "") : `<div class="placeholder">The job ads do not mention benefits.</div>`;
  const ex = st.experience || [];
  let expBody = `<div class="placeholder">The job ads do not say how many years of experience they want.</div>`;
  if (st.n_years_stated && st.n_years_stated < 5) expBody = `<div class="placeholder">Only ${st.n_years_stated} of ${st.relevant} ads ${st.n_years_stated === 1 ? "states" : "state"} the years of experience: too few to show a typical ask.</div>`;
  if (st.n_years_stated >= 5) {
    const max = Math.max(...ex.map((b2) => b2.count), 1);
    const topI = ex.reduce((m, b2, i) => (b2.count > ex[m].count ? i : m), 0);
    expBody = `<div class="colchart" style="padding-top:4px"><div class="cols wide" style="height:150px;gap:10px">${ex.map((b2, i) => `<button class="col ${i === topI ? "hi" : ""}" data-exp="${i}" data-tip="${esc(b2.label)}: ${b2.count} job ads"><em>${b2.count}</em><span style="height:${(b2.count / max) * 78}%"></span></button>`).join("")}</div>
      <div class="col-labels" style="gap:10px">${ex.map((b2) => `<span style="text-align:center">${esc(b2.label)}</span>`).join("")}</div></div>
      <div class="legend">From ${st.n_years_stated} of ${st.relevant} ads that state the years.</div>`;
  }
  const dm = st.degree_mix || {};
  if (dm.required || dm.preferred) expBody += segBar("University degree", dm, ["required", "preferred", "not mentioned"], { required: "Required", preferred: "Preferred", "not mentioned": "Not mentioned" }, "not mentioned").replace('class="seg-row"', 'class="seg-row" style="margin-top:16px"');
  else if (Object.keys(dm).length) expBody += `<p class="note-line">University degree: not stated in the ads read.</p>`;
  html += `<div class="row r-2">${panel("perks", "Benefits competitors offer", pk.length ? `${esc(pk[0].title)} is the most common benefit, in ${esc(s[pk[0].stat_id].display)} of ads.` : "", perkBody, "Share of ads")}
    ${panel("experience", "Experience asked for", has("years_median") ? `Most ads ask for about ${esc(s.years_median.display)} of experience.` : "", expBody)}</div>`;

  // ---------- locations, kinds of job, titles
  const ar = (st.areas || []).slice(0, 6);
  R.area = ar.map((a, i) => ({ name: a.title, value: a.count / (ar[0].count || 1), label: String(a.count), tip: `${a.title}: ${a.count} job ads`, stat: a.stat_id, cls: i === 0 ? "f-d3" : "f-d1" }));
  const lvTop = topKey(st.seniority_mix);
  const kinds = segBar("Type of job", st.contract_mix || {}, KINDS, KIND_NAME, "Not stated")
    + segBar(flex ? `Where people work · ${flex.display} remote or hybrid` : "Where people work", st.work_mode_mix, MODES, MODE_NAME)
    + segBar(lvTop ? `Experience asked for · mostly ${LEVEL_NAME[lvTop.key].toLowerCase()}` : "Experience asked for", st.seniority_mix, LEVELS, LEVEL_NAME);
  const tit = (st.titles || []).slice(0, 6);
  R.tit = tit.map((t, i) => ({ name: t.title, value: t.count / (tit[0].count || 1), label: String(t.count), tip: `"${t.title}" (all levels): ${t.count} job ads`, stat: t.stat_id, cls: i === 0 ? "f-d3" : "f-d1" }));
  html += `<div class="row r-3">${panel("locations", "Where the jobs are", ar.length ? `${esc(ar[0].title)} has the most open jobs.` : "", ar.length ? hbars(R.area, "area") : `<div class="placeholder">All ads list the same place.</div>`)}
    ${panel("", "What kind of jobs", "Share of job ads.", kinds || `<div class="placeholder">No data</div>`)}
    ${panel("", "Job titles in use", tit.length ? `"${esc(tit[0].title)}" is the title candidates will search for.` : "", tit.length ? hbars(R.tit, "tit") : `<div class="placeholder">No titles</div>`, "Job ads")}</div>`;

  // ---------- actions + findings
  if (b) {
    const acts = b.recommendations.actions || [];
    html += `<div class="row r-2">${panel("actions", "What to do", "Click a step to see the job ads behind it.", acts.length ? `<ol class="recs">${acts.map((a, i) => `<li data-action="${i}">${esc(a.text)}</li>`).join("")}</ol>` : `<div class="placeholder">No recommendations</div>`)}
      ${panel("findings", "Key findings", "Each one is checked against the job ads.", b.insights.map((i, k) => {
        const big = (s[i.stat_ids[0]] || {}).display || "";
        return `<div class="finding"><div class="big">${esc(big)}</div><h4>${esc(i.headline || "")}</h4>
          <p>${esc(i.claim)}${i.so_what ? ` <b>${esc(i.so_what)}</b>` : ""}</p>
          <div class="side">${confMeter(i.confidence)}<button data-ins="${k}">${i.n ? `${i.n} job ads →` : "Public data →"}</button></div></div>`;
      }).join(""), "Confidence")}</div>`;

    // ---------- job ad kit
    const r = b.recommendations, ad = r.job_ad;
    const fill = (t) => esc(t).replace(/\[([^\]]+)\]/g, '<mark class="fill">[$1]</mark>');
    const list = (xs) => `<ul>${xs.map((x) => `<li>${fill(x)}</li>`).join("")}</ul>`;
    const kitTop = `<dl class="kit">
        <div><dt>Job title</dt><dd>${esc(r.job_title)}</dd></div>
        <div><dt>Salary range to post</dt><dd>${esc(r.salary_band || "Not enough data")}<small>${esc(r.salary_band_note)}</small></dd></div>
        <div><dt>Lead with these skills</dt><dd><div class="chipset">${r.top_skills.map((x) => `<span>${esc(x)}</span>`).join("")}</div></dd></div></dl>`;
    const adBody = ad ? `<div class="jobad-grid"><article class="ad-doc" id="adDoc">
        <h3>${esc(ad.title)}</h3>
        <div class="ad-meta"><span>${fill(ad.location)}</span><span>${fill(ad.work_pattern)}</span><span>${fill(ad.job_type)}</span><span>${fill(ad.level)}</span></div>
        <p><b>Salary:</b> ${fill(ad.salary)}</p>
        ${ad.reports_to ? `<div class="ad-meta"><span>${fill(ad.reports_to)}</span><span>${fill(ad.visa)}</span><span>${fill(ad.closing)}</span></div>` : ""}
        <h4>About the role</h4><p>${fill(ad.about)}</p>
        <h4>What you will do</h4>${list(ad.duties)}
        <h4>What you need</h4>${list(ad.must_have.concat(ad.experience ? [ad.experience] : []))}
        ${ad.nice_to_have.length ? `<h4>Nice to have</h4>${list(ad.nice_to_have)}` : ""}
        <h4>What we offer</h4>${list(["Salary: " + ad.salary].concat(ad.benefits))}
        <h4>How to apply</h4><p>${fill(ad.apply)}</p>
        ${ad.fair_hiring ? `<p class="ad-fair">${fill(ad.fair_hiring)}</p>` : ""}
      </article>
      <aside class="ad-side">
        <div class="src-head">Checks before posting</div>
        <ul class="checks">${ad.checks.map((c) => `<li class="${c.ok ? "ok" : "todo"}"><i>${c.ok ? "✓" : "!"}</i>${esc(c.text)}</li>`).join("")}</ul>
        <div class="src-head" style="margin-top:14px">Benefits</div><p class="note-line">${esc(ad.benefits_note)}</p>
        <div class="actions-row"><button class="btn primary small" id="copyAd">Copy full job ad</button><button class="btn small" id="copyJd">Copy opening line</button></div>
        <p class="note-line">Highlighted parts in [square brackets] are for the client to fill in.</p>
      </aside></div><p id="jd" class="hidden">${esc(r.jd_opener)}</p>`
      : `<div class="ad"><p id="jd">${esc(r.jd_opener)}</p><div class="actions-row"><button class="btn small" id="copyJd">Copy text</button></div></div>`;
    html += panel("jobad", "Job ad kit", "A full job ad built from the market data, ready for the client to complete.", kitTop + adBody);

    // ---------- where the data came from
    const srcs = (b.market && b.market.sources) || [];
    if (srcs.length) {
      const tagCls = (x) => (x.status === "used" ? "blue" : x.status.startsWith("failed") ? "harder" : "");
      const rows = (kind) => srcs.filter((x) => x.kind === kind).map((x) => `<tr class="${x.status === "used" ? "" : "internal"}"><td class="src-name"><a href="${esc(x.url)}" target="_blank" rel="noopener noreferrer">${esc(x.label)}</a></td><td class="muted-cell">${esc(x.what)}</td><td><span class="tag ${tagCls(x)}" ${x.status.startsWith("failed") ? `data-tip="${esc(x.status)}"` : ""}>${esc(x.status.startsWith("failed") ? "failed" : x.status)}</span></td><td class="n">${x.count != null && x.kind === "job ads" ? x.count : ""}</td></tr>`).join("");
      const group = (kind, label) => { const r = rows(kind); return r ? `<tbody><tr class="src-group"><th colspan="4">${label}</th></tr>${r}</tbody>` : ""; };
      const used = srcs.filter((x) => x.status === "used").length;
      html += panel("sources", "Where the data came from", `<span class="internal">${used} of ${srcs.length} free sources were used for this brief. The others need a key, do not cover this place, or found nothing.</span><span class="client-only">The job sites and public data behind this brief.</span>`,
        `<table class="table src-table"><colgroup><col class="c-src"><col><col class="c-status"><col class="c-n"></colgroup>
          <thead><tr><th>Source</th><th>What it gives</th><th>Status</th><th class="n">Job ads used</th></tr></thead>
          ${group("job ads", "Job ads")}${group("market data", "Market data")}</table>`);
    }

    // ---------- method
    const n = b.run_notes;
    html += `<details class="notes internal" id="method"><summary>How this brief was made</summary>
      <p><b>Questions the assistant asked</b></p>${n.questions_asked.length ? `<ul>${n.questions_asked.map((q) => `<li>${esc(q.question)} <span class="muted">→</span> ${esc(q.answer)}</li>`).join("")}</ul>` : `<p class="muted">None: the request was clear.</p>`}
      ${n.assumptions.length ? `<p><b>Assumptions</b></p><ul>${n.assumptions.map((a) => `<li>${esc(a)}</li>`).join("")}</ul>` : ""}
      <p><b>Searches</b></p><ul>${n.searches.map((x) => `<li>"${esc(x.query)}" in ${esc(x.where || "the whole country")}: ${x.new} new job ads${x.error ? ` <span class="muted">(${esc(x.error)})</span>` : ""}</li>`).join("")}</ul>
      ${n.broaden_steps.length ? `<p><b>Search widened</b></p><ul>${n.broaden_steps.map((x) => `<li>${esc(x.action)}</li>`).join("")}</ul>` : ""}
      <p>${n.postings_fetched} job ads found · ${n.postings_relevant} matched the role · ${n.postings_analysed} read in detail.<br>Every number was checked against the job ads before this brief was shown (${esc(n.verifier)}).<br>Writing: ${esc(n.llm)}</p>
      ${n.errors.length ? `<p><b>Problems handled along the way</b></p><ul>${n.errors.slice(0, 10).map((e) => `<li class="muted">${esc(e)}</li>`).join("")}</ul>` : ""}
    </details>
    <div class="source">Source: ${esc(n.data_source)}.<span class="screen-only"> Click any number, bar or row to see the job ads behind it.</span></div>`;
  }

  const root = $("brief");
  root.innerHTML = html;
  root.querySelectorAll("[data-stat]").forEach((el) => (el.onclick = () => openEvidence(el.dataset.stat)));
  root.querySelectorAll(".hbar[data-g]").forEach((el) => (el.onclick = () => openEvidence(R[el.dataset.g][el.dataset.row].stat)));
  root.querySelectorAll("[data-hist]").forEach((el) => (el.onclick = () => { const h = hist[el.dataset.hist]; openIds(`Salary ${h.label} a year`, `${h.count} job ads in this range`, h.posting_ids); }));
  root.querySelectorAll("[data-exp]").forEach((el) => (el.onclick = () => { const x = (st.experience || [])[el.dataset.exp]; openIds(`Ads asking for ${x.label} of experience`, `${x.count} job ads`, x.posting_ids); }));
  root.querySelectorAll("[data-week]").forEach((el) => (el.onclick = () => { const w = wk[el.dataset.week]; openIds(`New in the week starting ${w.label}`, st.weekly_source === "board" ? `${w.count} job ads on Adzuna · ${w.posting_ids.length} of them read and matched` : `${w.count} job ads`, w.posting_ids); }));
  if (b) {
    root.querySelectorAll("[data-action]").forEach((el) => (el.onclick = () => openEvidence(b.recommendations.actions[el.dataset.action].stat_ids[0])));
    root.querySelectorAll("[data-ins]").forEach((el) => (el.onclick = () => openEvidence(b.insights[el.dataset.ins].stat_ids[0])));
    $("shareBtn").onclick = () => $("exportDlg").showModal();
    $("presentBtn").onclick = startPresent;
    const cj = $("copyJd");
    cj.onclick = () => { navigator.clipboard.writeText($("jd").textContent); cj.textContent = "Copied"; };
    if ($("copyAd")) $("copyAd").onclick = () => { navigator.clipboard.writeText(b.recommendations.job_ad.text); $("copyAd").textContent = "Copied"; };
  }
  if ($("budgetIn")) { $("budgetIn").oninput = renderBudget; renderBudget(); }
  bindTips(root);
  renderNav();
}

// ------------------------------------------------------------------ side menu: jump to a part of the dashboard
function renderNav() {
  const nav = $("sectionNav");
  const shown = (el) => el && el.getClientRects().length > 0; // skip sections hidden in this view (e.g. internal ones)
  const items = NAV.filter(([id]) => shown($(id)));
  nav.innerHTML = `<div class="nav-title">This brief</div><div class="sections">${items.map(([id, label, d]) => `<a href="#${id}" data-sec="${id}">${I(d)}${esc(label)}</a>`).join("")}</div>`;
  nav.querySelectorAll("a").forEach((a) => (a.onclick = (e) => { e.preventDefault(); const t = $(a.dataset.sec); if (t.tagName === "DETAILS") t.open = true; t.scrollIntoView({ behavior: "smooth", block: "start" }); }));
  spy();
}
function spy() {
  const links = [...$("sectionNav").querySelectorAll("a")];
  if (!links.length) return;
  let cur = links[0];
  for (const a of links) { const el = $(a.dataset.sec); if (el && el.getClientRects().length && el.getBoundingClientRect().top < 140) cur = a; }
  links.forEach((a) => a.classList.toggle("on", a === cur));
}
window.addEventListener("scroll", () => requestAnimationFrame(spy), { passive: true });

// ------------------------------------------------------------------ presentation: a real 16:9 deck, one takeaway per slide
let slideIdx = 0;
function deckSlides() {
  const b = S.data.brief, st = S.data.stats, s = st.stats, r = b.recommendations, V = VERDICT[st.outlook] || VERDICT.Competitive;
  const date = new Date(b.generated_at).toLocaleDateString(undefined, { day: "numeric", month: "long", year: "numeric" });
  const client = ($("expClient") && $("expClient").value.trim()) || "";
  const payOk = st.pay.n_disclosed >= 5 && s.pay_median && s.pay_median.display;
  const out = [];
  const slideH = (kicker, title, body, cls = "") => `<section class="slide ${cls}"><div class="s-kicker">${esc(kicker)}</div><h2 class="s-title">${title}</h2><div class="s-body">${body}</div></section>`;
  const bars = (rows, max) => `<div class="s-bars">${rows.map((x) => `<div class="s-bar"><span class="s-bar-name">${esc(x.name)}${x.tag ? ` <em>${esc(x.tag)}</em>` : ""}</span><span class="s-bar-track"><span style="width:${Math.max(2, (x.value / (max || 1)) * 100)}%;${x.muted ? "background:#bfc8cf" : ""}"></span></span><b>${esc(x.label)}</b></div>`).join("")}</div>`;

  // 1. title
  out.push(`<section class="slide s-cover"><div class="s-brand"><span class="brand-mark">${LOGO}</span>Talent Market Scout</div>
    <div><div class="s-kicker">Hiring market brief</div><h1>${esc(b.role)}</h1><div class="s-place">${esc(b.location)}</div></div>
    <div class="s-meta">${client ? `Prepared for <b>${esc(client)}</b> · ` : ""}${esc(date)} · ${esc(b.run_notes.postings_relevant)} current job ads</div></section>`);

  // 2. in one minute
  const tiles = [
    ["How hard to hire", `<i class="s-dot" style="background:${V.color}"></i>${esc(V.word)}`],
    ...(r.pay_level && s[`pay_median:${r.pay_level}`] ? [
      [`Typical pay, ${(LEVEL_NAME[r.pay_level] || r.pay_level).toLowerCase()}`, esc(s[`pay_median:${r.pay_level}`].display)],
      ["Most offers", esc(r.salary_band.replace(" per year", ""))],
    ] : [
      ["Typical yearly pay", payOk ? esc(s.pay_median.display) : "Not enough data"],
      ["Most offers", payOk ? `${esc(s.pay_p25.display)} – ${esc(s.pay_p75.display)}` : "–"],
    ]),
    ["Companies hiring", esc(s.distinct_employers.display)],
  ];
  const first = r.actions[0];
  out.push(slideH("In one minute", esc(b.summary), `<div class="s-tiles">${tiles.map(([k, v]) => `<div class="s-tile"><span>${esc(k)}</span><b>${v}</b></div>`).join("")}</div>
    ${first ? `<div class="s-callout"><span>First step</span>${esc(first.text.split(". ").slice(0, 2).join(". ").replace(/\.?$/, "."))}</div>` : ""}`, "s-onemin"));

  // 3. difficulty
  const sig = b.hiring_outlook.signals.filter((x) => x.points !== 0).concat(b.hiring_outlook.signals.filter((x) => x.points === 0)).slice(0, 4);
  const ORDER = ["Favourable", "Competitive", "Hard to fill"], oi = ORDER.indexOf(st.outlook);
  // First sentence of the reason, without a repeated "Rated hard to fill because" and without a doubled full stop.
  const why = cap(b.hiring_outlook.reason.split(". ")[0].replace(/\.+$/, "").replace(/^rated [a-z ]+?(?: because|:)\s*/i, ""));
  out.push(slideH("How hard is this hire?", `${esc(V.word)}. ${esc(why)}.`,
    `<div class="s-scale">${ORDER.map((o, k) => `<div class="${k === oi ? "on" : ""}" style="${k === oi ? `--c:${V.color}` : ""}"><span></span>${esc(VERDICT[o].word)}</div>`).join("")}</div>
     <ul class="s-signals">${sig.map((x) => `<li><span class="s-chip ${x.points > 0 ? "up" : x.points < 0 ? "down" : ""}">${x.points > 0 ? "Harder" : x.points < 0 ? "Easier" : "Neutral"}</span><div><b>${esc(x.name)}</b> · ${esc(x.value)}<small>${esc(x.why)}</small></div></li>`).join("")}</ul>`));

  // 4. pay
  if (payOk) {
    const pts = st.pay_points || [];
    // Axis from the 5th to 95th percentile so one outlier does not squash the picture; dots beyond sit at the edge.
    const q = (f) => pts.length ? pts[Math.min(pts.length - 1, Math.max(0, Math.round(f * (pts.length - 1))))] : null;
    // Lead with the level the recruiter is hiring for when 10+ salaries back it, as the dashboard does.
    const tl = st.target_level, tlS = (k) => s[`${k}:${tl}`];
    const lvOk = !!(tl && tlS("pay_median") && tlS("pay_p25") && tlS("pay_p75") && tlS("pay_median").n >= 10);
    const P = lvOk
      ? { p25: tlS("pay_p25"), p75: tlS("pay_p75"), med: tlS("pay_median") }
      : { p25: s.pay_p25, p75: s.pay_p75, med: s.pay_median };
    const v25 = lvOk ? P.p25.value : st.pay.p25, v75 = lvOk ? P.p75.value : st.pay.p75, vMed = lvOk ? P.med.value : st.pay.median;
    const lvWord = lvOk ? (LEVEL_NAME[tl] || cap(tl)).toLowerCase() : "";
    const lo = Math.min(v25 * 0.8, st.pay.p25 * 0.8, q(0.05) ?? st.pay.p25), hi = Math.max(v75 * 1.2, st.pay.p75 * 1.2, q(0.95) ?? st.pay.p75);
    const at = (v) => Math.max(0, Math.min(100, ((v - lo) / (hi - lo)) * 100));
    const bv = S.budget && budgetVerdict(parseBudget(S.budget));
    const dots = pts.map((v) => `<i style="left:${at(v)}%"></i>`).join("");
    const head = lvOk
      ? `For a ${esc(lvWord)} hire, half of offers sit between <span class="hl">${esc(P.p25.display)}</span> and <span class="hl">${esc(P.p75.display)}</span> a year.`
      : `Half of all offers sit between <span class="hl">${esc(P.p25.display)}</span> and <span class="hl">${esc(P.p75.display)}</span> a year.`;
    const note = lvOk
      ? `The band is ${esc(lvWord)} pay, from ${P.med.n} salaries. Each dot is one job ad with a salary at any level (${pts.length || st.pay.n_disclosed} ads); typical across all levels is ${esc(s.pay_median.display)}.`
      : `Each dot is one job ad that shows a salary (${pts.length || st.pay.n_disclosed} ads). ${esc(s.pay_p75.display)} would beat 3 out of 4 of them.`;
    out.push(slideH("What to pay", head,
      `<div class="s-range"><div class="s-range-track"><div class="s-range-band" style="left:${at(v25)}%;width:${at(v75) - at(v25)}%"></div><div class="s-range-dots">${dots}</div>
         <div class="s-range-mid" style="left:${at(vMed)}%"><b>Typical${lvOk ? ` ${esc(lvWord)}` : ""} ${esc(P.med.display)}</b></div>
         ${bv ? `<div class="s-range-budget" style="left:${at(bv.n)}%"><b>Client budget ${esc(money(bv.n))}</b></div>` : ""}</div>
         <div class="s-range-axis"><span>${esc(money(lo))}</span><span>${esc(money(hi))}</span></div></div>
       <p class="s-note">${bv ? `${esc(cap(bv.word))}: ${esc(bv.text)}` : note}</p>`));
  }

  // 5. competition
  const emp = st.employers.slice(0, 6);
  if (emp.length) {
    const ag = s.agency_share;
    out.push(slideH("Who you are competing with", `${esc(s.distinct_employers.display)} companies are hiring.${ag && ag.value >= 10 ? ` ${esc(ag.display)} of the ads are from recruitment agencies.` : ""}`,
      bars(emp.map((e) => ({ name: e.company, value: e.count, label: `${e.count} ads`, tag: e.agency ? "Agency" : "", muted: e.agency })), emp[0].count)));
  }

  // 6. skills
  const lead = (st.skills || []).filter((k) => !k.niche && k.share >= 0.1).slice(0, 6);
  if (lead.length) out.push(slideH("Skills to lead with", `Companies most often ask for ${esc(lead.slice(0, 3).map((k) => k.skill).join(", "))}.`, bars(lead.map((k) => ({ name: k.skill, value: k.share, label: s[k.stat_id].display })), lead[0].share)));
  else if ((st.skills || []).length) {
    const named = (st.skills || []).filter((k) => !k.niche).slice(0, 5);
    out.push(slideH("Skills", "Few job ads name specific skills, so agree the must-haves with the hiring manager.",
      `${bars(named.map((k) => ({ name: k.skill, value: k.share, label: s[k.stat_id].display, muted: true })), 1)}<p class="s-note">Share of all ${esc(b.run_notes.postings_relevant)} ads naming each skill. Under 10% is too rare to call a must-have.</p>`));
  }

  // 7. market trend
  const mk = b.market || {}, tr = (mk.trends || [])[0];
  if (tr && tr.change_12m != null) {
    out.push(slideH("The wider market", `${esc(tr.name)} are <span class="hl">${tr.change_12m >= 0 ? "up" : "down"} ${Math.abs(tr.change_12m)}%</span> on a year ago.`,
      `<div class="s-chart">${trendChart((mk.trends || []).filter((x) => x.points.length))}</div><p class="s-note">Indeed Hiring Lab, national figures, week of ${esc(tr.latest_date)}.</p>`));
  }

  // 8. what to do
  out.push(slideH("What to do", "Recommended next steps", `<ol class="s-steps">${r.actions.slice(0, 4).map((a) => `<li>${esc(a.text)}</li>`).join("")}</ol>`));

  // 9. job ad
  const ad = r.job_ad;
  if (ad) out.push(slideH("The job ad", esc(ad.title), `<div class="s-ad"><div><span>Salary</span><b>${esc(ad.salary)}</b></div><div><span>Where and how</span><b>${esc(ad.location)} · ${esc(ad.work_pattern.replace(/\[|\]/g, ""))}</b></div>
      <div><span>Must-have skills</span><b>${esc(ad.must_have.join(", ").replace(/\[|\]/g, ""))}</b></div><div><span>Level</span><b>${esc(ad.level.replace(/\[|\]/g, ""))}</b></div></div>`));

  // 10. close
  const used = (mk.sources || []).filter((x) => x.status === "used").map((x) => x.label);
  out.push(`<section class="slide s-end"><div class="s-kicker">Thank you</div><h2 class="s-title">Every number comes from current job ads${used.length ? " and public data" : ""}.</h2>
    <p class="s-note">${used.length ? `Sources: ${esc(used.join(", "))}.` : esc(b.run_notes.data_source)}</p><div class="s-brand"><span class="brand-mark">${LOGO}</span>Talent Market Scout</div></section>`);
  return out;
}
function showSlide() {
  const all = $("deck").querySelectorAll(".slide");
  slideIdx = Math.max(0, Math.min(all.length - 1, slideIdx));
  all.forEach((el, k) => el.classList.toggle("on", k === slideIdx));
  $("deckNo").textContent = `${slideIdx + 1} / ${all.length}`;
  $("deckProg").style.width = `${((slideIdx + 1) / all.length) * 100}%`;
}
function slide(d) { slideIdx += d; showSlide(); }
function startPresent() {
  let deck = $("deck");
  if (!deck) { deck = document.createElement("div"); deck.id = "deck"; deck.className = "deck"; document.body.appendChild(deck); }
  deck.innerHTML = `<div class="deck-stage">${deckSlides().join("")}</div>
    <div class="deck-bar"><button id="deckPrev" aria-label="Previous slide">←</button><span id="deckNo"></span><button id="deckNext" aria-label="Next slide">→</button><button id="deckExit">Exit</button></div>
    <div class="deck-prog"><span id="deckProg"></span></div>`;
  $("deckPrev").onclick = () => slide(-1);
  $("deckNext").onclick = () => slide(1);
  $("deckExit").onclick = stopPresent;
  deck.querySelector(".deck-stage").onclick = (e) => { if (!e.target.closest("button")) slide(e.clientX < innerWidth / 3 ? -1 : 1); };
  document.body.classList.add("present");
  slideIdx = 0; showSlide();
  document.documentElement.requestFullscreen?.().catch(() => {});
}
function stopPresent() {
  document.body.classList.remove("present");
  if ($("deck")) $("deck").remove();
  if (document.fullscreenElement) document.exitFullscreen?.();
}
document.addEventListener("keydown", (e) => {
  if (!document.body.classList.contains("present")) return;
  if (e.key === "ArrowRight" || e.key === "PageDown" || e.key === " ") { e.preventDefault(); slide(1); }
  if (e.key === "ArrowLeft" || e.key === "PageUp") { e.preventDefault(); slide(-1); }
  if (e.key === "Escape") stopPresent();
});

// ------------------------------------------------------------------ tooltip
function bindTips(root) {
  const tip = $("tip");
  root.querySelectorAll("[data-tip]").forEach((el) => {
    el.onmouseenter = () => { tip.textContent = el.dataset.tip; tip.classList.remove("hidden"); };
    el.onmousemove = (e) => { tip.style.left = Math.min(window.innerWidth - 270, e.clientX + 14) + "px"; tip.style.top = e.clientY + 14 + "px"; };
    el.onmouseleave = () => tip.classList.add("hidden");
  });
}

// ------------------------------------------------------------------ evidence drawer
function openEvidence(statId) {
  const st = S.data.stats.stats[statId];
  if (!st) return;
  if (statId.startsWith("ext:")) {  // public data: no job ads behind it, point to the source instead
    const mk = (S.data.brief && S.data.brief.market) || S.data.stats.market || {};
    const name = statId.startsWith("ext:trend") ? "hiringlab" : statId.startsWith("ext:gh") ? "github" : statId.startsWith("ext:onet") ? "onet" : "bls";
    const src = (mk.sources || []).find((x) => x.name === name) || {};
    $("drawerTitle").textContent = `${st.label}: ${st.display}`;
    $("drawerSub").textContent = "Public data, not job ads";
    $("drawerList").innerHTML = `<li><div class="e-title"><a href="${esc(src.url || "#")}" target="_blank" rel="noopener noreferrer">${esc(src.label || "Source")}</a></div><div class="e-meta">${esc(src.what || "")}</div></li>`;
    $("drawer").classList.remove("hidden");
    return;
  }
  const ids = st.posting_ids || [];
  openIds(`${st.label}: ${st.display}`, ids.length ? `${ids.length} job ads behind this number` : `Worked out from ${st.n} job ads`, ids);
}
function openIds(title, sub, ids) {
  $("drawerTitle").textContent = title;
  $("drawerSub").textContent = sub;
  const P = S.data.postings || {};
  if (!Object.keys(P).length) {
    $("drawerList").innerHTML = `<li class="muted">The job ads will be listed when the brief is finished.</li>`;
  } else {
    $("drawerList").innerHTML = (ids || []).slice(0, 200).map((id) => {
      const p = P[id]; if (!p) return "";
      const pay = p.salary_min || p.salary_max ? `${p.salary_is_predicted ? "Adzuna estimate, excluded · " : "pay as posted "}${Math.round(p.salary_min || p.salary_max).toLocaleString()}${p.salary_max && p.salary_max !== p.salary_min ? "–" + Math.round(p.salary_max).toLocaleString() : ""}` : "pay not stated";
      return `<li><div class="e-title">${p.url ? `<a href="${esc(p.url)}" target="_blank" rel="noopener noreferrer">${esc(p.title)}</a>` : esc(p.title)}</div>
        <div class="e-meta">${esc(p.company || "Employer not stated")} · ${esc(p.location || "")} · ${esc((p.created || "").slice(0, 10))} · ${esc(pay)}${p.applicants != null ? ` · ${p.applicants} applied` : ""}${p.source && p.source !== "adzuna" ? ` · via ${esc(p.source)}` : ""}</div></li>`;
    }).join("") || `<li class="muted">No individual postings for this number.</li>`;
  }
  $("drawer").classList.remove("hidden");
}
function closeDrawer() { $("drawer").classList.add("hidden"); }

// ------------------------------------------------------------------ client view, export and print
function setClientView(on) {
  S.clientView = on;
  document.body.classList.toggle("client-view", on);
}
function coverHtml(client) {
  const b = S.data.brief, s = S.data.stats.stats, r = b.recommendations;
  const date = new Date(b.generated_at).toLocaleDateString(undefined, { day: "numeric", month: "long", year: "numeric" });
  const facts = [
    ["How hard to hire", b.hiring_outlook.rating],
    [r.pay_level ? `Typical pay, ${(LEVEL_NAME[r.pay_level] || r.pay_level).toLowerCase()}` : "Typical yearly pay", r.salary_band ? (r.pay_level && s[`pay_median:${r.pay_level}`] ? s[`pay_median:${r.pay_level}`].display : s.pay_median.display) : "Not enough data"],
    ["Usual range", r.salary_band ? r.salary_band.replace(" per year", "") : "–"],
    ["Open job ads", s.relevant_postings.display],
    ["Companies hiring", s.distinct_employers.display],
  ];
  return `<div class="cover-brand"><span class="brand-mark">${LOGO}</span>Talent Market Scout</div>
    <div class="cover-kicker">Hiring market brief</div>
    <h1>${esc(b.role)}<br><span>${esc(b.location)}</span></h1>
    <div class="cover-meta">${client ? `Prepared for <b>${esc(client)}</b> · ` : ""}${esc(date)}</div>
    <div class="cover-facts">${facts.map(([k, v]) => `<div><span>${esc(k)}</span><b>${esc(v)}</b></div>`).join("")}</div>
    <p class="cover-summary">${esc(b.summary)}</p>
    ${(() => { const v = S.budget && budgetVerdict(parseBudget(S.budget)); return v ? `<p class="cover-budget"><b>Client budget ${esc(money(v.n))}:</b> ${esc(v.word)}. More than ${v.pctl}% of offers.</p>` : ""; })()}
    <div class="cover-actions"><div class="cover-kicker">First steps</div><ol>${r.actions.slice(0, 3).map((a) => `<li>${esc(a.text)}</li>`).join("")}</ol></div>
    <div class="cover-foot">Every number comes from current job ads or named public data. ${esc(b.run_notes.postings_relevant)} job ads analysed.</div>`;
}
function exportChoice() {
  return { client: $("expClient").value.trim(), view: document.querySelector('input[name="expView"]:checked').value };
}
function setupExport() {
  $("expCancel").onclick = () => $("exportDlg").close();
  $("expDoc").onclick = () => {
    const { client, view } = exportChoice();
    const q = new URLSearchParams({ view, ...(client ? { client } : {}) });
    location.href = `/api/runs/${S.runId}/brief.md?${q}`;
    $("exportDlg").close();
  };
  // Print layout: a cover page in front, chosen version applied. Used for the on-screen preview and for printing.
  let undo = null;
  const enterPrintLayout = () => {
    if (undo) return;
    const { client, view } = exportChoice();
    const was = S.clientView, t = document.title;
    setClientView(view === "client");
    const cov = document.createElement("section");
    cov.id = "cover"; cov.className = "cover";
    cov.innerHTML = coverHtml(client);
    $("brief").prepend(cov);
    document.title = `${S.data.brief.role} ${S.data.brief.location} hiring market brief${client ? " for " + client : ""}`;
    undo = () => { cov.remove(); document.title = t; setClientView(was); document.body.classList.remove("previewing"); $("previewBar").classList.add("hidden"); undo = null; };
  };
  const printNow = () => {
    enterPrintLayout();
    const previewing = document.body.classList.contains("previewing");
    const done = () => { window.removeEventListener("afterprint", done); if (!previewing && undo) undo(); };
    window.addEventListener("afterprint", done);
    setTimeout(() => window.print(), 50);
  };
  $("expPdf").onclick = () => { $("exportDlg").close(); printNow(); };
  $("expPreview").onclick = () => {
    $("exportDlg").close();
    enterPrintLayout();
    document.body.classList.add("previewing");
    $("previewBar").classList.remove("hidden");
    window.scrollTo(0, 0);
  };
  $("pvSave").onclick = printNow;
  $("pvClose").onclick = () => undo && undo();
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && document.body.classList.contains("previewing") && undo) undo(); });
}

boot();
