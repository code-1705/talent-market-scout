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
    <div class="actions"><button class="btn primary" id="pGo">Approve and search</button></div>`;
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
function fmtPct(x) { return `${Math.round(x * 100)}%`; }

function renderBrief() {
  const { brief: b, stats: st } = S.data;
  const s = st.stats;
  const role = b ? b.role : $("progTitle").textContent;
  const kpi = (id, label) => s[id] ? `<button class="kpi clickable" data-stat="${esc(id)}"><div class="kpi-value">${esc(s[id].display)}</div><div class="kpi-label">${esc(label)}</div></button>` : "";
  const thin = st.relevant < 30;

  let html = `
    <div class="brief-head">
      <div>
        <h2>${esc(role)}${b ? `, ${esc(b.location)}` : ""}</h2>
        <div class="sub">${b ? `${esc(new Date(b.generated_at).toLocaleString())} · ${esc(b.run_notes.data_source)}` : "Numbers are in. Writing the brief…"}</div>
      </div>
      ${b ? `<div class="downloads"><a class="btn small" href="/api/runs/${S.runId}/brief.md">Markdown</a><a class="btn small" href="/api/runs/${S.runId}/brief.json">JSON</a></div>` : ""}
    </div>`;
  if (thin) html += `<div class="banner"><b>Thin evidence.</b> Only ${st.relevant} relevant postings${b && b.run_notes.broaden_steps.length ? ` after ${b.run_notes.broaden_steps.length} wider searches` : ""}. Treat findings as directional.</div>`;
  if (b) html += `<div class="summary">${esc(b.summary)}</div>`;
  html += `<div class="outlook"><div class="outlook-word">${esc(st.outlook)}</div><div class="outlook-reason">${b ? esc(b.hiring_outlook.reason) : ""}</div></div>`;
  html += `<div class="kpis">${kpi("relevant_postings", "relevant postings")}${kpi("pay_median", "median pay / year")}${kpi("pay_disclosed_share", "state their pay")}${kpi("distinct_employers", "employers hiring")}${kpi("fresh_7d_share", "posted in last 7 days")}</div>`;

  if (st.skills.length) {
    const max = st.skills[0].share || 1;
    const lead = b ? b.recommendations.top_skills.map((x) => x.toLowerCase()) : [];
    html += `<div class="section"><div class="section-title">Skills employers ask for</div><div class="bars">` +
      st.skills.slice(0, 10).map((k) => `
        <button class="bar clickable ${lead.includes(k.skill.toLowerCase()) ? "lead" : ""}" data-stat="${esc(k.stat_id)}">
          <span class="bar-name">${esc(k.skill)}</span>
          <span class="bar-track"><span class="bar-fill" style="width:${(k.share / max) * 100}%"></span></span>
          <span class="bar-val">${fmtPct(k.share)} · ${k.count}</span>
        </button>`).join("") + `</div></div>`;
  }

  const p = st.pay;
  if (p.median != null && p.min != null) {
    const lo = p.min, hi = p.max, span = hi - lo || 1, pos = (v) => ((v - lo) / span) * 100;
    html += `<div class="section"><div class="section-title">Pay (annual, ${esc(p.currency)}, ${p.n_disclosed} postings)</div>
      <div class="payline"><div class="track"></div>
        <div class="iqr" style="left:${pos(p.p25)}%;width:${pos(p.p75) - pos(p.p25)}%"></div>
        <div class="med" style="left:${pos(p.median)}%"></div>
        <div class="lbl" style="left:${Math.max(4, pos(p.p25))}%">${esc(s.pay_p25.display)}</div>
        <div class="lbl" style="left:${Math.min(96, pos(p.p75))}%">${esc(s.pay_p75.display)}</div>
      </div>
      <div class="pay-grid">${kpi("pay_p25", "25th percentile")}${kpi("pay_median", "median")}${kpi("pay_p75", "75th percentile")}</div>
      <div class="sub">${p.n_predicted_excluded} Adzuna salary estimates excluded · ${p.hourly_converted} hourly and ${p.monthly_converted} monthly figures annualised · ${p.n_dropped_outliers} implausible values dropped</div></div>`;
  } else {
    html += `<div class="section"><div class="section-title">Pay</div><div class="muted">Not enough postings state pay to give a range.</div></div>`;
  }

  if (st.employers.length) {
    const max = st.employers[0].count || 1;
    html += `<div class="section"><div class="section-title">Top hiring employers</div><div class="bars">` +
      st.employers.slice(0, 6).map((e) => `
        <button class="bar clickable" data-stat="${esc(e.stat_id)}"><span class="bar-name">${esc(e.company)}</span>
        <span class="bar-track"><span class="bar-fill" style="width:${(e.count / max) * 100}%"></span></span>
        <span class="bar-val">${e.count}</span></button>`).join("") + `</div></div>`;
  }

  if (b) {
    html += `<div class="section"><div class="section-title">Insights</div><ul class="insights">` +
      b.insights.map((i) => `<li><div class="clickable" data-stat="${esc(i.stat_ids[0])}">${esc(i.claim)}</div><div><span class="tag ${esc(i.confidence)}">${esc(i.confidence)}</span><span class="n">${i.n} postings</span></div></li>`).join("") + `</ul></div>`;
    const r = b.recommendations;
    html += `<div class="section"><div class="section-title">For the job ad</div>
      <dl class="recs"><dt>Title</dt><dd>${esc(r.job_title)}</dd><dt>Salary band</dt><dd>${esc(r.salary_band || "Not enough data")} <span class="muted">· ${esc(r.salary_band_note)}</span></dd><dt>Lead with</dt><dd>${r.top_skills.map(esc).join(", ")}</dd></dl>
      <div class="jd" id="jd">${esc(r.jd_opener)}</div>
      <div class="actions"><button class="btn small" id="copyJd">Copy</button></div></div>`;
    html += `<div class="section"><div class="section-title">Why "${esc(b.hiring_outlook.rating)}"</div><table class="signals"><tr><th>Signal</th><th>Value</th><th>Points</th><th>Why</th></tr>` +
      b.hiring_outlook.signals.map((x) => `<tr><td>${esc(x.name)}</td><td>${esc(x.value)}</td><td>${x.points > 0 ? "+" : ""}${x.points}</td><td>${esc(x.why)}</td></tr>`).join("") + `</table></div>`;
    const n = b.run_notes;
    html += `<div class="section"><details class="notes"><summary>Run notes</summary>
      <p><b>Questions asked</b></p>${n.questions_asked.length ? `<ul>${n.questions_asked.map((q) => `<li>${esc(q.question)} <span class="muted">→</span> ${esc(q.answer)}</li>`).join("")}</ul>` : `<p class="muted">None: the request was clear.</p>`}
      ${n.assumptions.length ? `<p><b>Assumptions</b></p><ul>${n.assumptions.map((a) => `<li>${esc(a)}</li>`).join("")}</ul>` : ""}
      <p><b>Searches</b></p><ul>${n.searches.map((x) => `<li>${esc(x.query)} · ${esc(x.where)}: ${x.new} new${x.total_available != null ? ` of ${x.total_available}` : ""}${x.error ? ` <span class="muted">(${esc(x.error)})</span>` : ""}</li>`).join("")}</ul>
      ${n.broaden_steps.length ? `<p><b>Search widened</b></p><ul>${n.broaden_steps.map((x) => `<li>Step ${x.rung}: ${esc(x.action)} (had ${x.relevant_before})</li>`).join("")}</ul>` : ""}
      <p>Fetched ${n.postings_fetched} · relevant ${n.postings_relevant} · analysed ${n.postings_analysed}<br>Verifier: ${esc(n.verifier)}<br>LLM: ${esc(n.llm)}</p>
      ${n.errors.length ? `<p><b>Handled errors</b></p><ul>${n.errors.slice(0, 10).map((e) => `<li class="muted">${esc(e)}</li>`).join("")}</ul>` : ""}
    </details></div>`;
  }
  $("brief").innerHTML = html;
  $("brief").querySelectorAll("[data-stat]").forEach((el) => (el.onclick = () => openEvidence(el.dataset.stat)));
  const cj = $("copyJd");
  if (cj) cj.onclick = () => { navigator.clipboard.writeText($("jd").textContent); cj.textContent = "Copied"; };
}

// ------------------------------------------------------------------ evidence drawer
function openEvidence(statId) {
  const st = S.data.stats.stats[statId];
  if (!st) return;
  $("drawerTitle").textContent = `${st.label}: ${st.display}`;
  const ids = st.posting_ids || [];
  $("drawerSub").textContent = ids.length ? `${ids.length} postings behind this number (sample: ${st.n})` : `Computed over ${st.n} postings`;
  const P = S.data.postings || {};
  if (!Object.keys(P).length) {
    $("drawerList").innerHTML = `<li class="muted">Postings will be listed when the brief is finished.</li>`;
  } else {
    $("drawerList").innerHTML = ids.slice(0, 200).map((id) => {
      const p = P[id]; if (!p) return "";
      const pay = p.salary_min || p.salary_max ? `${p.salary_is_predicted ? "estimate, excluded · " : ""}${Math.round(p.salary_min || p.salary_max).toLocaleString()}${p.salary_max && p.salary_max !== p.salary_min ? "–" + Math.round(p.salary_max).toLocaleString() : ""}` : "pay not stated";
      return `<li><div class="e-title">${p.url ? `<a href="${esc(p.url)}" target="_blank" rel="noopener noreferrer">${esc(p.title)}</a>` : esc(p.title)}</div>
        <div class="e-meta">${esc(p.company || "Employer not stated")} · ${esc(p.location || "")} · ${esc((p.created || "").slice(0, 10))} · ${esc(pay)}</div></li>`;
    }).join("") || `<li class="muted">No individual postings for this number.</li>`;
  }
  $("drawer").classList.remove("hidden");
}
function closeDrawer() { $("drawer").classList.add("hidden"); }

boot();
