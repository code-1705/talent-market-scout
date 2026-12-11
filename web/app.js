// Talent Market Scout dashboard. Plain JS, no build step.
// Voice uses the browser's Web Speech API; typing works the same everywhere.

const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

const S = { voice: false, runId: null, idx: 0, es: null, data: null, qQueue: [], answers: {}, curQ: null, phase: "idle", t0: 0, timer: null };

// ------------------------------------------------------------------ boot
async function boot() {
  try {
    const c = await (await fetch("/api/config")).json();
    const parts = [];
    parts.push(c.stub_llm ? "<b>Demo mode</b>: no AI key set, simple rules write the text" : `Written by ${esc(c.llm)}`);
    parts.push(c.offline_jobs ? "<b>sample job ads</b>, not real ones (no job-site key set)" : "live job ads from Adzuna");
    if (c.chaos) parts.push(`chaos ${Math.round(c.chaos * 100)}%`);
    $("mode").innerHTML = parts.join(" · ");
  } catch (e) { $("mode").textContent = "Server not reachable"; }
  loadHistory();
  $("newBtn").onclick = openIntake;
  $("send").onclick = sendInput;
  $("say").addEventListener("keydown", (e) => { if (e.key === "Enter") sendInput(); });
  setupVoice();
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

async function openPast(id) {
  S.runId = id;
  const r = await fetch(`/api/runs/${id}`);
  if (!r.ok) return;
  S.data = await r.json();
  show("brief");
  renderBrief();
  loadHistory();
}

function show(which) {
  $("empty").classList.toggle("hidden", which !== "empty");
  $("progress").classList.toggle("hidden", which !== "progress" && which !== "progress+brief");
  $("brief").classList.toggle("hidden", which !== "brief" && which !== "progress+brief");
  if (which !== "plan") $("planCard").classList.add("hidden");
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
  recog.onerror = (e) => { stopListening(); if (e.error === "not-allowed") $("voiceNote").textContent = "Microphone blocked. Type instead."; };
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
  if (!r.ok) throw new Error(await r.text());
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

// ------------------------------------------------------------------ brief (board-report layout)
const pct = (x) => `${Math.round(x * 100)}%`;
const LEVELS = ["intern", "junior", "mid", "senior", "lead", "unspecified"];
const MODES = ["remote", "hybrid", "onsite", "unspecified"];
const MODE_NAME = { remote: "Remote", hybrid: "Hybrid", onsite: "In the office", unspecified: "Not stated" };
const LEVEL_NAME = { intern: "Intern", junior: "Junior", mid: "Mid-level", senior: "Senior", lead: "Lead", unspecified: "Not stated" };
const RAMP = ["var(--d1)", "var(--d2)", "var(--d3)", "var(--d4)"];
const SOFT = new Set(["communication", "customer service", "stakeholder management", "teamwork", "problem solving", "leadership", "time management", "attention to detail"]);
const VERDICT = {
  "Favourable": { line: "This role should be easy to fill.", color: "var(--good)", word: "Easy to fill" },
  "Competitive": { line: "Hiring for this role is competitive.", color: "var(--warn)", word: "Competitive" },
  "Hard to fill": { line: "This role will be hard to fill.", color: "var(--bad)", word: "Hard to fill" },
};
const CONF_HELP = { High: "High confidence: based on 30 or more job ads that agree with each other.", Medium: "Medium confidence: based on 10 or more job ads.", Low: "Low confidence: fewer than 10 job ads, or they disagree a lot. Treat as a rough guide." };
const cap = (s) => s.charAt(0).toUpperCase() + s.slice(1);
const ARROW = {
  up: `<svg viewBox="0 0 20 20" aria-hidden="true"><circle cx="10" cy="10" r="9" fill="none" stroke="var(--bad)" stroke-width="1.5"/><path d="M10 14V6M6.5 9.5 10 6l3.5 3.5" fill="none" stroke="var(--bad)" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg>`,
  down: `<svg viewBox="0 0 20 20" aria-hidden="true"><circle cx="10" cy="10" r="9" fill="none" stroke="var(--good)" stroke-width="1.5"/><path d="M10 6v8M6.5 10.5 10 14l3.5-3.5" fill="none" stroke="var(--good)" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg>`,
  flat: `<svg viewBox="0 0 20 20" aria-hidden="true"><circle cx="10" cy="10" r="9" fill="none" stroke="var(--rest)" stroke-width="1.5"/><path d="M6 10h8" stroke="var(--muted)" stroke-width="1.8" stroke-linecap="round"/></svg>`,
};

function sec(no, name, title, body) {
  return `<section class="sec"><div class="sec-head"><span class="sec-no">${no}</span><span class="sec-name">${esc(name)}</span><h2 class="sec-title">${esc(title)}</h2></div>${body}</section>`;
}
function block(title, sub, body) {
  return `<div class="block"><h3 class="block-title">${esc(title)}</h3><div class="block-sub">${sub || "&nbsp;"}</div>${body}</div>`;
}
function hbars(rows, group) {
  return `<div class="hbars">` + rows.map((r, i) => `
    <button class="hbar" data-g="${group}" data-row="${i}" data-tip="${esc(r.tip)}">
      <span class="hbar-name">${esc(r.name)}</span>
      <span class="hbar-track"><span class="hbar-fill ${r.cls || ""}" style="width:${Math.max(1, r.value * 100)}%"></span></span>
      <span class="hbar-val">${esc(r.label)}</span>
    </button>`).join("") + `</div>`;
}
function sparkline(buckets) {
  if (!buckets || buckets.length < 2) return "";
  const max = Math.max(...buckets.map((b) => b.count), 1), w = 100, h = 24, n = buckets.length;
  const pts = buckets.map((b, i) => `${(i / (n - 1)) * w},${h - 3 - (b.count / max) * (h - 6)}`);
  const last = pts[pts.length - 1].split(",");
  return `<svg class="spark" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none" aria-hidden="true">
    <polyline points="${pts.join(" ")}" fill="none" stroke="var(--rest)" stroke-width="2" vector-effect="non-scaling-stroke" stroke-linejoin="round" stroke-linecap="round"/>
    <circle cx="${last[0]}" cy="${last[1]}" r="3.5" fill="var(--d3)" stroke="var(--paper)" stroke-width="2" vector-effect="non-scaling-stroke"/></svg>`;
}
function segBar(name, mix, order, names) {
  const total = Object.values(mix).reduce((a, b) => a + b, 0);
  if (!total) return "";
  const keys = order.filter((k) => mix[k]);
  const known = keys.filter((k) => k !== "unspecified");
  const color = (k) => (k === "unspecified" ? "var(--rule-2)" : RAMP[known.length <= 1 ? 2 : Math.round((known.indexOf(k) / (known.length - 1)) * 3)]);
  const blocks = keys.map((k) => {
    const share = mix[k] / total, c = color(k);
    return `<button style="flex:${mix[k]};background:${c}" class="${c === "var(--d3)" || c === "var(--d4)" ? "on-dark" : "on-light"}" data-tip="${esc(names[k])}: ${mix[k]} job ads (${pct(share)})">${share >= 0.09 ? pct(share) : ""}</button>`;
  }).join("");
  const legend = keys.map((k) => `<span><i style="background:${color(k)};${k === "unspecified" ? "border:1px solid var(--rule)" : ""}"></i>${esc(names[k])}</span>`).join("");
  return `<div class="seg-row"><div class="seg-name">${esc(name)}</div><div class="seg">${blocks}</div><div class="legend">${legend}</div></div>`;
}
function confMeter(c) {
  const k = { High: 3, Medium: 2, Low: 1 }[c] || 1;
  return `<span class="conf" data-tip="${esc(CONF_HELP[c] || "")}"><span>${[1, 2, 3].map((i) => `<i class="${i <= k ? "on" : ""}"></i>`).join("")}</span>${esc(c)} confidence</span>`;
}
function topKey(mix, skip = "unspecified") {
  const e = Object.entries(mix).filter(([k]) => k !== skip).sort((a, b) => b[1] - a[1]);
  const total = Object.entries(mix).filter(([k]) => k !== skip).reduce((a, [, v]) => a + v, 0);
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
  const date = b ? new Date(b.generated_at).toLocaleDateString(undefined, { day: "numeric", month: "long", year: "numeric" }) : "";

  // ---------- masthead
  let html = `<header class="masthead">
      <div><div class="kicker">Hiring market brief${date ? ` · ${esc(date)}` : ""}</div>
        <h1>${esc(role)}${b ? ` in ${esc(b.location)}` : ""}</h1>
        <div class="dek">Based on ${st.relevant} matching job ads from ${has("distinct_employers") ? s.distinct_employers.display : "–"} companies${has("window_days") ? `, posted in the last ${esc(s.window_days.display)}` : ""}.</div></div>
      ${b ? `<div class="tools">
        <button class="btn primary" id="presentBtn"><svg viewBox="0 0 16 16"><path d="M2 3h12v8H2zM8 11v3M5 14h6" fill="none" stroke="currentColor" stroke-width="1.5"/></svg>Present</button>
        <button class="btn" id="printBtn">Print / PDF</button>
        <a class="btn" href="/api/runs/${S.runId}/brief.md">Download</a></div>` : ""}
    </header>`;
  if (thin) html += `<div class="note"><b>Limited data.</b> Only ${st.relevant} matching job ads were found${b && b.run_notes.broaden_steps.length ? `, even after widening the search ${b.run_notes.broaden_steps.length} times` : ""}. Treat the numbers as a rough guide.</div>`;

  // ---------- verdict
  const drivers = (b ? b.hiring_outlook.signals : st.outlook_signals).map((x) => `
    <div class="driver" data-tip="${esc(x.why)}">${x.points > 0 ? ARROW.up : x.points < 0 ? ARROW.down : ARROW.flat}
      <div><div class="driver-name">${esc(x.name)} <span class="muted" style="font-weight:400">· ${esc(x.value)}</span></div><div class="driver-why">${esc(x.why)}</div></div>
      <div class="driver-eff">${x.points > 0 ? "Harder" : x.points < 0 ? "Easier" : "No effect"}</div></div>`).join("");
  html += `<div class="verdict">
      <div>
        <div class="pill"><i style="background:${V.color}"></i>${esc(V.word)}</div>
        <div class="verdict-line">${esc(V.line)}</div>
        <div class="meter" style="--zone:${V.color}"><div class="meter-track">${ORDER.map((_, i) => `<span class="${i === oi ? "on" : ""}"></span>`).join("")}</div>
          <div class="meter-labels">${ORDER.map((o, i) => `<span class="${i === oi ? "on" : ""}">${esc(VERDICT[o].word)}</span>`).join("")}</div></div>
        <p class="summary">${b ? esc(b.summary) : "Writing the summary…"}</p>
      </div>
      <div><div class="drivers-title">What is driving this</div>${drivers}</div>
    </div>`;

  // ---------- key figures
  const fig = (id, label, value, note, extra = "") => `<button class="figure" ${id ? `data-stat="${esc(id)}"` : ""}><span class="fig-label">${esc(label)}</span><span class="fig-value">${esc(value)}</span><span class="fig-note">${note}</span>${extra}</button>`;
  html += `<div class="figures">
    ${fig("relevant_postings", "Open job ads", st.relevant, has("fresh_7d_share") ? `${esc(s.fresh_7d_share.display)} went up this week` : "", sparkline(st.weekly))}
    ${fig(payOk ? "pay_median" : "", "Typical yearly pay", payOk ? s.pay_median.display : "Not enough data", payOk ? `Half of offers: ${esc(s.pay_p25.display)} to ${esc(s.pay_p75.display)}` : "Too few ads show a salary")}
    ${fig("distinct_employers", "Companies hiring", has("distinct_employers") ? s.distinct_employers.display : "0", has("top5_employer_share") ? `The 5 busiest post ${esc(s.top5_employer_share.display)} of ads` : "")}
    ${fig("pay_disclosed_share", "Ads that show salary", has("pay_disclosed_share") ? s.pay_disclosed_share.display : "–", `${st.pay.n_disclosed} of ${st.relevant} job ads`, `<div class="share-bar"><span style="width:${st.pay.share_disclosed * 100}%"></span></div>`)}
  </div>`;

  let no = 0;
  const N = () => String(++no).padStart(2, "0");

  // ---------- recommendations
  if (b && b.recommendations.actions && b.recommendations.actions.length) {
    html += sec(N(), "Recommendations", "What we recommend", `<ol class="recs">${b.recommendations.actions.map((a, i) => `<li data-action="${i}" data-tip="Click to see the job ads behind this"><span>${esc(a.text)}</span></li>`).join("")}</ol>`);
  }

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
      <div class="legend"><span><i style="background:var(--d3)"></i>Where half of all offers fall</span><span><i style="background:var(--rest)"></i>Lower or higher offers</span><span><i style="border-left:2px dashed var(--ink);width:0;height:11px;border-radius:0"></i>Typical offer</span></div>`;
  }
  const lv = st.pay_by_level || [];
  let lvBody = `<div class="placeholder">Not enough salaries at different experience levels.</div>`;
  let lvTitle = "Pay by experience level";
  if (lv.length) {
    const max = Math.max(...lv.map((x) => x.median));
    R.lvl = lv.map((x, i) => ({ name: LEVEL_NAME[x.level] || cap(x.level), value: x.median / max, label: s[x.stat_id].display, tip: `${LEVEL_NAME[x.level]}: typical pay ${s[x.stat_id].display}, from ${x.n} job ads`, stat: x.stat_id, cls: RAMP[Math.min(3, i)].replace("var(--", "f-").replace(")", "") }));
    lvBody = hbars(R.lvl, "lvl");
    if (lv.length >= 2) lvTitle = `From ${s[lv[0].stat_id].display} (${LEVEL_NAME[lv[0].level].toLowerCase()}) to ${s[lv[lv.length - 1].stat_id].display} (${LEVEL_NAME[lv[lv.length - 1].level].toLowerCase()})`;
  }
  const payNotes = [st.pay.n_predicted_excluded ? `${st.pay.n_predicted_excluded} salary guesses added by the job site are not counted` : "", st.pay.hourly_converted + st.pay.monthly_converted ? `${st.pay.hourly_converted + st.pay.monthly_converted} hourly or monthly salaries converted to yearly` : ""].filter(Boolean).join(" · ");
  html += sec(N(), "Pay", payOk ? `Half of all offers fall between ${s.pay_p25.display} and ${s.pay_p75.display} a year.` : "Too few job ads show a salary to set a pay range.",
    `<div class="cols-wide">${block("How offers are spread", `Yearly pay in ${esc(st.pay.currency)}, from ${st.pay.n_disclosed} job ads that show a salary`, histBody)}${block(lvTitle, "Typical yearly pay, by the experience level the ad asks for", lvBody)}</div>
     ${payNotes ? `<div class="source" style="padding-top:0;padding-bottom:16px">${esc(payNotes)}.</div>` : ""}`);

  // ---------- skills
  const sk = st.skills.slice(0, 12);
  const lead = [...sk].sort((a, b2) => SOFT.has(a.skill.toLowerCase()) - SOFT.has(b2.skill.toLowerCase()) || b2.share - a.share)[0];
  const tiers = [["must-have", "Must-have", "in half of ads or more", "f-d4", "var(--d4)"], ["common", "Often asked", "in 1 of 4 ads or more", "f-d2", "var(--d2)"], ["differentiator", "Sometimes asked", "in fewer than 1 of 4 ads", "", "var(--rest)"]];
  R.skill = [];
  let skillBody = `<div class="placeholder">No skills were found in the job ads.</div>`;
  if (sk.length) {
    skillBody = tiers.map(([key, name, sub, cls, col]) => {
      const rows = sk.filter((k) => (k.tier || "differentiator") === key);
      if (!rows.length) return "";
      const start = R.skill.length;
      rows.forEach((k) => R.skill.push({ name: k.skill, value: k.share, label: pct(k.share), tip: `${k.skill}: asked for in ${k.count} of ${st.relevant} job ads`, stat: k.stat_id, cls }));
      return `<div class="tier"><i style="background:${col}"></i>${name} <em>${sub}</em></div>` + hbars(R.skill.slice(start), "skill").replace(/data-row="(\d+)"/g, (_, n) => `data-row="${start + Number(n)}"`);
    }).join("");
  }
  const tit = (st.titles || []).slice(0, 6);
  R.tit = tit.map((t, i) => ({ name: t.title, value: t.count / (tit[0].count || 1), label: String(t.count), tip: `"${t.title}" (all levels): ${t.count} job ads`, stat: t.stat_id, cls: i === 0 ? "f-d3" : "" }));
  html += sec(N(), "Skills", lead ? `${lead.skill} is asked for in ${pct(lead.share)} of job ads.` : "Skills asked for",
    `<div class="cols-wide">${block("Skills companies ask for", "Share of job ads that mention each skill", skillBody)}
      ${block(tit.length ? `"${tit[0].title}" is the job title most companies use` : "Job titles", "Number of job ads per title, all experience levels together", tit.length ? hbars(R.tit, "tit") : `<div class="placeholder">No titles</div>`)}</div>`);

  // ---------- demand
  const wk = st.weekly || [];
  let trend = "";
  if (wk.length >= 3) {
    const prev = wk.slice(0, -1).reduce((a, w) => a + w.count, 0) / (wk.length - 1), last = wk[wk.length - 1].count;
    trend = last > prev * 1.2 ? "New job ads are rising" : last < prev * 0.8 ? "New job ads are slowing down" : "New job ads are steady";
  }
  let weekBody = `<div class="placeholder">The job ads have no dates.</div>`;
  if (wk.length) {
    const max = Math.max(...wk.map((w) => w.count), 1);
    weekBody = `<div class="colchart" style="padding-top:6px"><div class="cols" style="height:140px">${wk.map((w, i) => `<button class="col ${i === wk.length - 1 ? "hi" : ""}" data-week="${i}" data-tip="Week starting ${esc(w.label)}: ${w.count} new job ads"><span style="height:${(w.count / max) * 100}%"></span></button>`).join("")}</div>
      <div class="col-labels">${wk.map((w, i) => `<span style="text-align:center">${wk.length <= 6 || (wk.length - 1 - i) % 2 === 0 ? esc(w.label) : ""}</span>`).join("")}</div></div>`;
  }
  const lvTop = topKey(st.seniority_mix), wmFlex = has("flexible_share") ? s.flexible_share.display : null;
  const mix = segBar(lvTop ? `${lvTop.share >= 0.5 ? "Most" : "The biggest group of"} ads ask for ${LEVEL_NAME[lvTop.key].toLowerCase()} people` : "Experience asked for", st.seniority_mix, LEVELS, LEVEL_NAME)
    + segBar(wmFlex ? `${wmFlex} offer remote or hybrid work` : "Where they work", st.work_mode_mix, MODES, MODE_NAME);
  html += sec(N(), "Demand", trend ? `${trend}: ${has("fresh_7d_share") ? s.fresh_7d_share.display : ""} of ads went up in the last week.` : "How much hiring is happening",
    `<div class="cols2">${block("New job ads per week", "The latest week is highlighted", weekBody)}${block("Who companies want", "Share of job ads", mix || `<div class="placeholder">No data</div>`)}</div>`);

  // ---------- competition
  const emp = st.employers.slice(0, 8);
  R.emp = emp.map((e, i) => ({ name: e.company, value: e.count / (emp[0].count || 1), label: String(e.count), tip: `${e.company}: ${e.count} job ads`, stat: e.stat_id, cls: i === 0 ? "f-d3" : "" }));
  const t5 = has("top5_employer_share") ? s.top5_employer_share : null;
  html += sec(N(), "Competition", t5 ? (t5.value < 35 ? `No single company dominates: the 5 busiest post only ${t5.display} of ads.` : `A few companies dominate: the 5 busiest post ${t5.display} of ads.`) : "Who else is hiring",
    `<div class="cols2">${block("Companies posting the most job ads", "Candidates will compare your offer with theirs", R.emp.length ? hbars(R.emp, "emp") : `<div class="placeholder">No company names in the ads</div>`)}
      ${block("How crowded is it?", "", `<div class="fig-value" style="font-size:48px">${has("distinct_employers") ? s.distinct_employers.display : "–"}</div><div class="fig-note" style="margin-bottom:18px">companies are hiring for this role right now</div>` +
        (t5 ? `<div class="seg-name">The 5 busiest companies vs everyone else</div><div class="seg"><button style="flex:${t5.value};background:var(--d3)" class="on-dark" data-stat="top5_employer_share" data-tip="The 5 busiest companies: ${t5.display} of ads">${t5.display}</button><button style="flex:${100 - t5.value};background:var(--rule-2)" class="on-light" data-tip="All other companies: ${100 - Math.round(t5.value)}% of ads">${100 - Math.round(t5.value)}%</button></div><div class="legend"><span><i style="background:var(--d3)"></i>5 busiest companies</span><span><i style="background:var(--rule-2);border:1px solid var(--rule)"></i>Everyone else</span></div>` : ""))}</div>`);

  // ---------- findings
  if (b) {
    html += sec(N(), "Key findings", "What the numbers say", `<div class="findings">${b.insights.map((i, k) => {
      const big = (s[i.stat_ids[0]] || {}).display || "";
      return `<article class="finding"><div class="big">${esc(big)}</div>
        <h4>${esc(i.headline || "")}</h4>
        <p class="claim">${esc(i.claim)}</p>
        ${i.so_what ? `<p class="means"><b>What it means:</b> ${esc(i.so_what)}</p>` : ""}
        <div class="foot">${confMeter(i.confidence)}<span>${i.n} job ads</span><button data-ins="${k}">See the job ads →</button></div></article>`;
    }).join("")}</div>`);

    // ---------- job ad
    const r = b.recommendations;
    html += sec(N(), "For the job ad", "A ready-to-use start for the job ad", `<div class="cols2">
      <div class="block"><div class="ad"><p id="jd">${esc(r.jd_opener)}</p></div><div class="actions-row"><button class="btn small" id="copyJd">Copy text</button></div></div>
      <div class="block"><dl class="facts"><dt>Job title</dt><dd>${esc(r.job_title)}</dd>
        <dt>Salary range</dt><dd>${esc(r.salary_band || "Not enough data")}<small>${esc(r.salary_band_note)}</small></dd>
        <dt>Lead with</dt><dd><div class="chipset">${r.top_skills.map((x) => `<span>${esc(x)}</span>`).join("")}</div></dd></dl></div></div>`);

    // ---------- method
    const n = b.run_notes;
    html += `<details class="notes"><summary>How this brief was made</summary>
      <p><b>Questions the assistant asked</b></p>${n.questions_asked.length ? `<ul>${n.questions_asked.map((q) => `<li>${esc(q.question)} <span class="muted">→</span> ${esc(q.answer)}</li>`).join("")}</ul>` : `<p class="muted">None: the request was clear.</p>`}
      ${n.assumptions.length ? `<p><b>Assumptions</b></p><ul>${n.assumptions.map((a) => `<li>${esc(a)}</li>`).join("")}</ul>` : ""}
      <p><b>Searches</b></p><ul>${n.searches.map((x) => `<li>"${esc(x.query)}" in ${esc(x.where || "the whole country")}: ${x.new} new job ads${x.error ? ` <span class="muted">(${esc(x.error)})</span>` : ""}</li>`).join("")}</ul>
      ${n.broaden_steps.length ? `<p><b>Search widened</b></p><ul>${n.broaden_steps.map((x) => `<li>${esc(x.action)}</li>`).join("")}</ul>` : ""}
      <p>${n.postings_fetched} job ads found · ${n.postings_relevant} matched the role · ${n.postings_analysed} read in detail.<br>Every number was checked against the job ads before this brief was shown (${esc(n.verifier)}).<br>Writing: ${esc(n.llm)}</p>
      ${n.errors.length ? `<p><b>Problems handled along the way</b></p><ul>${n.errors.slice(0, 10).map((e) => `<li class="muted">${esc(e)}</li>`).join("")}</ul>` : ""}
    </details>
    <div class="source">Source: ${esc(n.data_source)}. Click any number or chart to see the job ads behind it.</div>`;
  }

  html += `<div class="present-bar"><span id="slideNo"></span><button id="prevSlide">← Back</button><button id="nextSlide">Next →</button><button id="exitPresent">Exit (Esc)</button></div>`;
  const root = $("brief");
  root.innerHTML = html;
  root.querySelectorAll("[data-stat]").forEach((el) => (el.onclick = () => openEvidence(el.dataset.stat)));
  root.querySelectorAll(".hbar[data-g]").forEach((el) => (el.onclick = () => openEvidence(R[el.dataset.g][el.dataset.row].stat)));
  root.querySelectorAll("[data-hist]").forEach((el) => (el.onclick = () => { const h = hist[el.dataset.hist]; openIds(`Salary ${h.label} a year`, `${h.count} job ads in this range`, h.posting_ids); }));
  root.querySelectorAll("[data-week]").forEach((el) => (el.onclick = () => { const w = wk[el.dataset.week]; openIds(`New in the week starting ${w.label}`, `${w.count} job ads`, w.posting_ids); }));
  if (b) {
    root.querySelectorAll("[data-action]").forEach((el) => (el.onclick = () => openEvidence(b.recommendations.actions[el.dataset.action].stat_ids[0])));
    root.querySelectorAll("[data-ins]").forEach((el) => (el.onclick = () => openEvidence(b.insights[el.dataset.ins].stat_ids[0])));
    $("printBtn").onclick = () => window.print();
    $("presentBtn").onclick = startPresent;
    $("prevSlide").onclick = () => slide(-1);
    $("nextSlide").onclick = () => slide(1);
    $("exitPresent").onclick = stopPresent;
    const cj = $("copyJd");
    cj.onclick = () => { navigator.clipboard.writeText($("jd").textContent); cj.textContent = "Copied"; };
  }
  bindTips(root);
}

// ------------------------------------------------------------------ presentation mode (one section per screen)
let slideIdx = 0;
function slides() {
  // Slide 1 is the title and the verdict together; every other part of the report is one slide.
  const els = [...$("brief").querySelectorAll(":scope > .masthead, :scope > .verdict, :scope > .figures, :scope > .sec")];
  const v = els.findIndex((e) => e.classList.contains("verdict"));
  return v > 0 ? [[els[0], els[v]], ...els.filter((_, i) => i !== 0 && i !== v).map((e) => [e])] : els.map((e) => [e]);
}
function showSlide() {
  const all = slides();
  slideIdx = Math.max(0, Math.min(all.length - 1, slideIdx));
  all.forEach((grp, i) => grp.forEach((el) => el.classList.toggle("slide-on", i === slideIdx)));
  $("slideNo").textContent = `${slideIdx + 1} / ${all.length}`;
  window.scrollTo(0, 0);
}
function slide(d) { slideIdx += d; showSlide(); }
function startPresent() {
  document.body.classList.add("present"); slideIdx = 0; showSlide();
  document.documentElement.requestFullscreen?.().catch(() => {});
}
function stopPresent() {
  document.body.classList.remove("present");
  slides().flat().forEach((el) => el.classList.remove("slide-on"));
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
        <div class="e-meta">${esc(p.company || "Employer not stated")} · ${esc(p.location || "")} · ${esc((p.created || "").slice(0, 10))} · ${esc(pay)}</div></li>`;
    }).join("") || `<li class="muted">No individual postings for this number.</li>`;
  }
  $("drawer").classList.remove("hidden");
}
function closeDrawer() { $("drawer").classList.add("hidden"); }

boot();
