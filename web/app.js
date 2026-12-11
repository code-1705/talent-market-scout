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
    parts.push(c.stub_llm ? "<b>Offline mode</b>: rules instead of Claude" : `<b>Model</b>: ${esc(c.llm)}`);
    parts.push(c.offline_jobs ? "<b>synthetic job data</b> (no Adzuna key)" : "live Adzuna data");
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
      <div class="h-meta">${esc(x.location)} · ${esc(x.outlook)} · ${esc(x.postings)} postings</div>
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

// ------------------------------------------------------------------ brief
const pct = (x) => `${Math.round(x * 100)}%`;
const LEVELS = ["intern", "junior", "mid", "senior", "lead", "unspecified"];
const MODES = ["remote", "hybrid", "onsite", "unspecified"];
const RAMP = ["var(--b1)", "var(--b2)", "var(--b3)", "var(--b4)", "var(--b5)", "var(--b6)"];
const DARK = new Set(["var(--b4)", "var(--b5)", "var(--b6)"]);
const cap = (s) => s.charAt(0).toUpperCase() + s.slice(1);

function card(title, sub, body, extra = "") {
  return `<section class="card ${extra}"><div class="card-title">${esc(title)}</div>${sub ? `<div class="card-sub">${sub}</div>` : `<div class="card-sub"></div>`}${body}</section>`;
}

function hbars(rows) {
  // rows: {name, value (0..1 of max), label, tip, stat?, ids?, cls?}
  return `<div class="hbars">` + rows.map((r, i) => `
    <button class="hbar" data-row="${i}" data-tip="${esc(r.tip)}">
      <span class="hbar-name">${esc(r.name)}</span>
      <span class="hbar-track"><span class="hbar-fill ${r.cls || ""}" style="width:${Math.max(1, r.value * 100)}%"></span></span>
      <span class="hbar-val">${esc(r.label)}</span>
    </button>`).join("") + `</div>`;
}

function sparkline(buckets) {
  if (!buckets || buckets.length < 2) return "";
  const max = Math.max(...buckets.map((b) => b.count), 1), w = 100, h = 24, n = buckets.length;
  const pts = buckets.map((b, i) => `${(i / (n - 1)) * w},${h - 2 - (b.count / max) * (h - 4)}`);
  const last = pts[pts.length - 1].split(",");
  return `<svg class="spark" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none" aria-hidden="true">
    <polyline points="${pts.join(" ")}" fill="none" stroke="var(--gray-bar)" stroke-width="2" vector-effect="non-scaling-stroke" stroke-linejoin="round" stroke-linecap="round"/>
    <circle cx="${last[0]}" cy="${last[1]}" r="3" fill="var(--b5)" stroke="#fff" stroke-width="2" vector-effect="non-scaling-stroke"/></svg>`;
}

function segBar(name, mix, order) {
  const total = Object.values(mix).reduce((a, b) => a + b, 0);
  if (!total) return "";
  const keys = order.filter((k) => mix[k]);
  const known = keys.filter((k) => k !== "unspecified");
  const color = (k) => (k === "unspecified" ? "var(--soft)" : RAMP[Math.min(5, 1 + Math.round((known.indexOf(k) / Math.max(1, known.length - 1)) * 4))]);
  const blocks = keys.map((k) => {
    const share = mix[k] / total, c = color(k);
    const label = share >= 0.09 ? pct(share) : "";
    return `<button style="flex:${mix[k]};background:${c}" class="${DARK.has(c) ? "on-dark" : "on-light"}" data-seg="${esc(k)}" data-tip="${esc(cap(k))}: ${mix[k]} postings (${pct(share)})">${label}</button>`;
  }).join("");
  const legend = keys.map((k) => `<span><i style="background:${color(k)};${k === "unspecified" ? "border:1px solid var(--line)" : ""}"></i>${esc(cap(k))}</span>`).join("");
  return `<div class="seg-row"><div class="seg-name">${esc(name)}</div><div class="seg">${blocks}</div><div class="legend">${legend}</div></div>`;
}

function renderBrief() {
  const { brief: b, stats: st } = S.data;
  const s = st.stats;
  const role = b ? b.role : $("progTitle").textContent;
  const handlers = []; // [selector, fn]
  const thin = st.relevant < 30;
  const ORDER = ["Favourable", "Competitive", "Hard to fill"];
  const oi = ORDER.indexOf(st.outlook);

  // ---------- header
  let html = `
    <div class="brief-head">
      <div>
        <div class="eyebrow">Talent market brief</div>
        <h2>${esc(role)}${b ? `, ${esc(b.location)}` : ""}</h2>
        <div class="sub">${b ? `${esc(new Date(b.generated_at).toLocaleString())} · ${st.relevant} relevant of ${st.fetched} postings fetched · ${esc(b.run_notes.data_source)}` : "Numbers are in. Writing the brief…"}</div>
      </div>
      ${b ? `<div class="head-actions"><button class="btn small" id="printBtn">Print / PDF</button><a class="btn small" href="/api/runs/${S.runId}/brief.md">Markdown</a><a class="btn small" href="/api/runs/${S.runId}/brief.json">JSON</a></div>` : ""}
    </div>`;
  if (thin) html += `<div class="banner"><b>Thin evidence.</b> Only ${st.relevant} relevant postings${b && b.run_notes.broaden_steps.length ? ` after ${b.run_notes.broaden_steps.length} wider searches` : ""}. Treat every number as directional.</div>`;

  // ---------- hero: outlook + KPIs
  const kpi = (id, label, note = "", extra = "") => s[id] ? `<button class="kpi" data-stat="${esc(id)}"><span class="kpi-label">${esc(label)}</span><span class="kpi-value">${esc(s[id].display)}</span>${note ? `<span class="kpi-note">${note}</span>` : ""}${extra}</button>` : "";
  const fresh = s.fresh_7d_share ? `${esc(s.fresh_7d_share.display)} posted in the last 7 days` : "";
  const payNote = s.pay_p25 && st.pay.n_disclosed >= 5 ? `middle half ${esc(s.pay_p25.display)} – ${esc(s.pay_p75.display)}` : "too few postings state pay";
  html += `<div class="grid g-hero">
    <section class="card outlook-card">
      <div class="card-title">Hiring outlook</div>
      <div class="outlook-word">${esc(st.outlook)}</div>
      <div><div class="scale">${ORDER.map((_, i) => `<div class="${i <= oi ? "on" : ""}"></div>`).join("")}</div>
        <div class="scale-labels">${ORDER.map((o, i) => `<span class="${i === oi ? "on" : ""}">${o}</span>`).join("")}</div></div>
      <p class="summary">${b ? esc(b.summary) : "Writing the summary…"}</p>
    </section>
    <div class="kpis">
      ${kpi("relevant_postings", "Open postings", fresh, sparkline(st.weekly))}
      ${kpi("pay_median", "Median pay / year", payNote)}
      ${kpi("distinct_employers", "Employers hiring", s.top5_employer_share ? `top 5 hold ${esc(s.top5_employer_share.display)}` : "")}
      ${kpi("pay_disclosed_share", "Ads that state pay", `${st.pay.n_disclosed} of ${st.relevant} postings`)}
    </div>
  </div>`;

  // ---------- what to do
  if (b && b.recommendations.actions && b.recommendations.actions.length) {
    html += `<div class="grid"><section class="card"><div class="card-title">What to do</div><div class="card-sub">Generated from the numbers below. Click one to see its evidence.</div>
      <ol class="todo">${b.recommendations.actions.map((a, i) => `<li data-action="${i}">${esc(a.text)}</li>`).join("")}</ol></section></div>`;
  }

  // ---------- pay
  const hist = st.pay_histogram || [];
  let payBody = `<div class="placeholder">Not enough postings state pay to chart it.</div>`;
  if (hist.length >= 2 && st.pay.median != null) {
    const max = Math.max(...hist.map((h) => h.count), 1);
    const lo = hist[0].lo, hi = hist[hist.length - 1].hi, at = (v) => ((v - lo) / (hi - lo)) * 100;
    const inIqr = (h) => h.hi > st.pay.p25 && h.lo < st.pay.p75;
    payBody = `<div class="cols-wrap"><div class="cols">
        ${hist.map((h, i) => `<button class="col ${inIqr(h) ? "hi" : ""}" data-hist="${i}" data-tip="${esc(h.label)}: ${h.count} postings"><span style="height:${(h.count / max) * 100}%"></span></button>`).join("")}
        <div class="refline" style="left:${at(st.pay.median)}%"><b>Median ${esc(s.pay_median.display)}</b></div>
      </div>
      <div class="col-labels">${hist.map((h, i) => `<span>${i % Math.ceil(hist.length / 6) === 0 ? esc(h.label.split("–")[0]) : ""}</span>`).join("")}</div></div>
      <div class="legend"><span><i style="background:var(--b5)"></i>Middle half of offers</span><span><i style="background:var(--gray-bar)"></i>Outside it</span></div>`;
  }
  const lv = st.pay_by_level || [];
  let levelBody = `<div class="placeholder">Need at least 3 postings with pay at two or more levels.</div>`;
  if (lv.length) {
    const max = Math.max(...lv.map((x) => x.median));
    const rows = lv.map((x) => ({ name: cap(x.level), value: x.median / max, label: s[x.stat_id].display, tip: `${cap(x.level)}: median ${s[x.stat_id].display} from ${x.n} postings`, stat: x.stat_id, cls: "fill-b5" }));
    levelBody = hbars(rows);
    handlers.push(["#lvl .hbar", (el) => openEvidence(rows[el.dataset.row].stat)]);
  }
  const payNotes = `${st.pay.n_predicted_excluded} Adzuna estimates excluded · ${st.pay.hourly_converted + st.pay.monthly_converted} hourly/monthly figures annualised · ${st.pay.n_dropped_outliers} implausible dropped`;
  html += `<div class="section-label">Pay <span>annual, ${esc(st.pay.currency)}, from ${st.pay.n_disclosed} postings that state it</span></div>
    <div class="grid g2">${card("Pay distribution", payNotes, payBody)}<div id="lvl">${card("Median pay by seniority", "Levels with at least 3 postings that state pay", levelBody)}</div></div>`;

  // ---------- skills + demand
  const tiers = [["must-have", "Must-have", "in half or more of ads", "fill-b6", "var(--b6)"], ["common", "Common", "25–50% of ads", "fill-b3", "var(--b3)"], ["differentiator", "Nice to have", "under 25%", "", "var(--gray-bar)"]];
  const sk = st.skills.slice(0, 12);
  let skillBody = `<div class="placeholder">No skills found in the posting text.</div>`;
  const skillRows = [];
  if (sk.length) {
    skillBody = tiers.map(([key, name, sub, cls, col]) => {
      const rows = sk.filter((k) => (k.tier || "differentiator") === key);
      if (!rows.length) return "";
      const start = skillRows.length;
      rows.forEach((k) => skillRows.push({ name: k.skill, value: k.share, label: pct(k.share), tip: `${k.skill}: ${k.count} of ${st.relevant} postings`, stat: k.stat_id, cls }));
      return `<div class="tier"><i style="background:${col}"></i>${name} <em>· ${sub}</em></div>` + hbars(skillRows.slice(start)).replace(/data-row="(\d+)"/g, (_, n) => `data-row="${start + Number(n)}"`);
    }).join("");
    handlers.push(["#skills .hbar", (el) => openEvidence(skillRows[el.dataset.row].stat)]);
  }
  const wk = st.weekly || [];
  let weekBody = `<div class="placeholder">No dates on postings.</div>`;
  if (wk.length) {
    const max = Math.max(...wk.map((w) => w.count), 1), every = wk.length > 6 ? 2 : 1;
    weekBody = `<div class="cols-wrap" style="padding-top:4px"><div class="cols" style="height:120px">${wk.map((w, i) => `<button class="col ${i === wk.length - 1 ? "hi" : ""}" data-week="${i}" data-tip="Week from ${esc(w.label)}: ${w.count} new postings"><span style="height:${(w.count / max) * 100}%"></span></button>`).join("")}</div>
      <div class="col-labels">${wk.map((w, i) => `<span>${(wk.length - 1 - i) % every === 0 ? esc(w.label) : ""}</span>`).join("")}</div></div>`;
  }
  const mixBody = segBar("Seniority asked for", st.seniority_mix, LEVELS) + segBar("Work mode", st.work_mode_mix, MODES);
  html += `<div class="section-label">Demand and skills <span>${st.relevant} relevant postings</span></div>
    <div class="grid g2"><div id="skills">${card("Skills employers ask for", "Share of postings that mention each skill", skillBody)}</div>
      <div style="display:grid;gap:16px;align-content:start">${card("New postings per week", "Latest week highlighted", weekBody)}${card("Who they want", "Share of analysed postings", mixBody || `<div class="placeholder">No data</div>`)}</div></div>`;

  // ---------- competition: employers + titles
  const emp = st.employers.slice(0, 8), tit = (st.titles || []).slice(0, 6);
  const empRows = emp.map((e, i) => ({ name: e.company, value: e.count / (emp[0].count || 1), label: String(e.count), tip: `${e.company}: ${e.count} postings`, stat: e.stat_id, cls: i === 0 ? "fill-b5" : "" }));
  const titRows = tit.map((t, i) => ({ name: t.title, value: t.count / (tit[0].count || 1), label: String(t.count), tip: `"${t.title}" (any level): ${t.count} postings`, stat: t.stat_id, cls: i === 0 ? "fill-b5" : "" }));
  handlers.push(["#emp .hbar", (el) => openEvidence(empRows[el.dataset.row].stat)]);
  handlers.push(["#tit .hbar", (el) => openEvidence(titRows[el.dataset.row].stat)]);
  html += `<div class="section-label">Competition <span>who else is hiring, and what they call the role</span></div>
    <div class="grid g2"><div id="emp">${card("Top hiring employers", "Postings per employer", empRows.length ? hbars(empRows) : `<div class="placeholder">No employer names</div>`)}</div>
      <div id="tit">${card("Job titles in use", "Seniority words removed, so all levels count together", titRows.length ? hbars(titRows) : `<div class="placeholder">No titles</div>`)}</div></div>`;

  // ---------- insights
  if (b) {
    html += `<div class="section-label">Key insights <span>confidence is set by rules: sample size and how consistent the data is</span></div>
      <div class="insights">${b.insights.map((i, k) => `<section class="card insight">
        <h4>${esc(i.headline || "")}</h4>
        <p class="claim">${esc(i.claim)}</p>
        ${i.so_what ? `<p class="sowhat">${esc(i.so_what)}</p>` : ""}
        <div class="foot"><span class="tag ${esc(i.confidence)}">${esc(i.confidence)}</span><span>${i.n} postings</span><button data-ins="${k}">See postings →</button></div>
      </section>`).join("")}</div>`;

    const r = b.recommendations;
    const sig = b.hiring_outlook.signals;
    html += `<div class="section-label">Hand-off <span>for the job ad, and why the outlook reads as it does</span></div>
      <div class="grid g2">
        ${card("For the job ad", "", `<dl class="jd-meta"><dt>Title</dt><dd>${esc(r.job_title)}</dd><dt>Salary band</dt><dd>${esc(r.salary_band || "Not enough data")}<div class="muted" style="font-weight:400;font-size:12px">${esc(r.salary_band_note)}</div></dd><dt>Lead with</dt><dd><div class="chipset">${r.top_skills.map((x) => `<span>${esc(x)}</span>`).join("")}</div></dd></dl>
          <div class="jd" id="jd">${esc(r.jd_opener)}</div><div class="actions-row"><button class="btn small" id="copyJd">Copy opener</button></div>`)}
        ${card(`Why "${b.hiring_outlook.rating}"`, `Score ${st.outlook_score >= 0 ? "+" : ""}${st.outlook_score}: 2 or more is hard to fill, 0 to 1 competitive, below 0 favourable`, `<table class="signals"><tr><th>Signal</th><th>Value</th><th>Pts</th></tr>` +
          sig.map((x) => `<tr data-tip="${esc(x.why)}"><td>${esc(x.name)}<div class="muted" style="font-size:12px">${esc(x.why)}</div></td><td>${esc(x.value)}</td><td><span class="pts ${x.points > 0 ? "p" : x.points < 0 ? "n" : "z"}">${x.points > 0 ? "+" : ""}${x.points}</span></td></tr>`).join("") + `</table>`)}
      </div>`;

    const n = b.run_notes;
    html += `<div class="grid"><section class="card"><details class="notes"><summary>How this brief was made</summary>
      <p><b>Questions asked</b></p>${n.questions_asked.length ? `<ul>${n.questions_asked.map((q) => `<li>${esc(q.question)} <span class="muted">→</span> ${esc(q.answer)}</li>`).join("")}</ul>` : `<p class="muted">None: the request was clear.</p>`}
      ${n.assumptions.length ? `<p><b>Assumptions</b></p><ul>${n.assumptions.map((a) => `<li>${esc(a)}</li>`).join("")}</ul>` : ""}
      <p><b>Searches</b></p><ul>${n.searches.map((x) => `<li>${esc(x.query)} · ${esc(x.where || "whole country")}: ${x.new} new${x.total_available != null ? ` of ${x.total_available}` : ""}${x.error ? ` <span class="muted">(${esc(x.error)})</span>` : ""}</li>`).join("")}</ul>
      ${n.broaden_steps.length ? `<p><b>Search widened</b></p><ul>${n.broaden_steps.map((x) => `<li>Step ${x.rung}: ${esc(x.action)} (had ${x.relevant_before})</li>`).join("")}</ul>` : ""}
      <p>Fetched ${n.postings_fetched} · relevant ${n.postings_relevant} · analysed ${n.postings_analysed}<br>Verifier: ${esc(n.verifier)}<br>LLM: ${esc(n.llm)}</p>
      ${n.errors.length ? `<p><b>Handled errors</b></p><ul>${n.errors.slice(0, 10).map((e) => `<li class="muted">${esc(e)}</li>`).join("")}</ul>` : ""}
    </details></section></div>`;
  }

  $("brief").innerHTML = html;
  const root = $("brief");
  root.querySelectorAll("[data-stat]").forEach((el) => (el.onclick = () => openEvidence(el.dataset.stat)));
  handlers.forEach(([sel, fn]) => root.querySelectorAll(sel).forEach((el) => (el.onclick = () => fn(el))));
  root.querySelectorAll("[data-hist]").forEach((el) => (el.onclick = () => { const h = hist[el.dataset.hist]; openIds(`Pay ${h.label}`, `${h.count} postings in this pay range`, h.posting_ids); }));
  root.querySelectorAll("[data-week]").forEach((el) => (el.onclick = () => { const w = wk[el.dataset.week]; openIds(`Posted in the week from ${w.label}`, `${w.count} postings`, w.posting_ids); }));
  if (b) {
    root.querySelectorAll("[data-action]").forEach((el) => (el.onclick = () => openEvidence(b.recommendations.actions[el.dataset.action].stat_ids[0])));
    root.querySelectorAll("[data-ins]").forEach((el) => (el.onclick = () => openEvidence(b.insights[el.dataset.ins].stat_ids[0])));
    $("printBtn").onclick = () => window.print();
    const cj = $("copyJd");
    cj.onclick = () => { navigator.clipboard.writeText($("jd").textContent); cj.textContent = "Copied"; };
  }
  bindTips(root);
}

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
  openIds(`${st.label}: ${st.display}`, ids.length ? `${ids.length} postings behind this number (sample: ${st.n})` : `Computed over ${st.n} postings`, ids);
}
function openIds(title, sub, ids) {
  $("drawerTitle").textContent = title;
  $("drawerSub").textContent = sub;
  const P = S.data.postings || {};
  if (!Object.keys(P).length) {
    $("drawerList").innerHTML = `<li class="muted">Postings will be listed when the brief is finished.</li>`;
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
