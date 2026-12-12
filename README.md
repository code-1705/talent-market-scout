# Talent Market Scout

A LangGraph agent that turns a hiring request ("Data Analyst, Bangalore") into a short, evidence-backed talent
market brief: how many jobs are open, what they pay, which skills employers want, and how hard the role will be to
fill. If the request is unclear, it asks first. **Every number in the brief links back to the job postings it came from.**

**Live demo: https://scout.vansshagarrwal.in** (real job ads and Claude; capped at 40 new briefs a day).

## The one idea

> **The LLM reads. Python counts. The LLM writes. Python checks.**

LLMs are good at reading messy postings and writing clear prose, and bad at arithmetic. So:

1. Claude **extracts facts per posting** (skills, seniority, work mode, pay period), in parallel batches.
2. Plain Python **computes every statistic**: counts, median and middle 50% of pay, skill shares, employer concentration.
   Each statistic gets an id and the list of postings behind it.
3. Claude **writes the brief** from that stats table only, citing the stat ids it uses.
4. A **verifier** checks every number in the draft against the table, then a second small Claude call checks that the
   words match the numbers ("most ads hide pay" when 61% show it is sent back). Problems go back to the writer with
   the exact issues (up to two rewrites); if it still fails, a deterministic template brief is used instead. Confidence tags and the
   hiring outlook are set by rules, not by the model.

The result: brief claim → stat id → posting ids → Adzuna links. The dashboard makes that chain clickable.

## What it looks like

![Front page: headline, ask box and a board of three real briefs](docs/screenshots/landing.png)

![Dashboard for Senior Software Engineer, India: six key numbers with senior pay, how hard the hire is, new job ads each week from Adzuna counts](docs/screenshots/dashboard.png)

<table><tr>
<td width="50%"><img src="docs/screenshots/slide-cover.png" alt="Present mode: cover slide"></td>
<td width="50%"><img src="docs/screenshots/slide-pay.png" alt="Present mode: pay slide, each dot is one job ad"></td>
</tr></table>

<p align="center"><img src="docs/screenshots/landing-mobile.png" alt="Front page on a phone" width="260"></p>

A market dashboard in the style of talent-intelligence tools (LinkedIn Talent Insights, Lightcast, TalentNeuron),
written in plain English for a recruiting head or a board, not for analysts.

- **New brief** opens a voice panel. Say the request; the assistant reads its questions aloud and listens for the
  answers (browser speech, Chrome/Edge). Typing works everywhere. The search plan appears as a card to approve or
  edit before anything is fetched, and the dashboard fills in **live**.
- **Top bar**: role and place, the period, how many job ads, and whether the data is live or sample. A yellow note
  flags weak data (few ads, or few ads showing a salary).
- **Six key numbers**: open job ads (weekly trend and change), companies hiring, typical yearly pay and usual range,
  share of ads showing salary, typical ad age, and hiring difficulty.
- **Panels**: how hard the hire is (easy / competitive / hard, with what makes it harder or easier), new ads per week,
  pay spread and pay by experience level, skills that pay more (pay of ads asking for a skill vs ads that
  do not), companies that pay the most, benefits competitors offer, years of experience and degree asked for,
  jobs posted more than once (a hard-to-fill sign), skills (must-have / often asked / nice to have), a competitor table, where
  the jobs are, type of job / work mode / experience mix, job titles in use, what to do, key findings with
  confidence, and a job ad kit: a full job ad draft (role, duties, must-have and nice-to-have skills, benefits,
  how to apply) built from the market data, with [brackets] for what the client fills in and checks before posting.
- **Wider market** (public data, not job ads): the trend of job ads for this kind of job over the last year, official
  pay next to the pay in the ads (US), the tools US ads for the occupation ask for, and how many developers list the
  city on GitHub. **Where the data came from** lists every source: used, needs a key, or does not cover this place.
- **Click any number, bar or table row** to see the job ads behind it. Hover for exact values.
- `/` is the public front page (what the product does, with real example results); the app itself is at `/dashboard`. Typing a role on the front page starts that brief in the dashboard.
- Every brief has its own link (`/brief/<id>`): share it, bookmark it, or use the browser's back button.
  The side menu jumps between panels; the list of recent briefs only shows on the start page.
- Side menu jumps between panels. **Present** opens a 10-slide 16:9 deck (cover, one minute, difficulty, pay, competition, skills, wider market, next steps, job ad); arrow keys or click to move, Esc to leave.
- **Check the client's budget**: type a figure ("150k", "14L") under the pay chart to see where it sits among real offers. It also appears on the PDF cover and the pay slide.
- **Look:** the Harbour theme (from a ferry-terminal palette): navy sidebar and navy-tinted greys, hull red only for the one main action, Big Shoulders Display for big numbers, Public Sans for text, square corners, no gradients.
- The dashboard always shows the **client view**: no internal notes (how the brief was made, data notes, sources that were not used). The full internal version is still a download from **Share / export**.
- **Model:** every LLM call uses Claude Haiku 5.5 at low effort (`claude-haiku-5-5`). Change it with `SCOUT_MODEL` and `SCOUT_EFFORT` in `.env`.
  **Share / export** can **Preview PDF** on screen first, and asks who the brief is for and which version (client-ready or full internal), then saves a PDF
  with a cover page or downloads the document (Markdown).
- Recruitment agencies are marked in the competitor list and left out of "Employers that pay the most"; skills
  that only appear in specialist job titles (e.g. SAP in "SAP Data Migration Analyst") are never suggested as lead
  skills; numbers from too few ads (pay by level under 5 salaries, years of experience under 5 ads) are not shown.
- Design: grey canvas, white panels, navy for the data that matters (checked to be colour-blind safe), grey for everything that
  is not the point, and green / amber / red only for hiring difficulty, always next to a word.

## Quick start

```bash
git clone https://github.com/code-1705/talent-market-scout && cd talent-market-scout
uv sync
uv run scout "Data Analyst, Bangalore" --offline      # no keys needed: synthetic data, rules instead of Claude
```

For real runs, copy `.env.example` to `.env` and add `ANTHROPIC_API_KEY` and a free Adzuna key
(`ADZUNA_APP_ID`, `ADZUNA_APP_KEY` from https://developer.adzuna.com). Every other source below is optional: each
one switches on when its key is set, and the ones with no key work in any live run. Then:

```bash
uv run scout "Data Analyst, Bangalore"                # CLI, asks questions in the terminal
uv run scout "Engineer, Texas" --review-plan          # also pause to approve/edit the search plan
uv run uvicorn scout.api:app --port 8000              # dashboard at http://127.0.0.1:8000
uv run pytest                                         # 86 tests, all offline
```

Useful flags: `--chaos 0.3` makes 30% of jobs-API calls fail (429s, timeouts) to show recovery;
`--offline` forces synthetic data and no LLM. Without keys the agent switches to offline mode by itself and says so
on screen and in the brief.

### Deploy

The live demo runs on one AWS Lightsail server (1 GB, Mumbai, about $7 a month): Docker Compose runs the app behind
Caddy, which gets and renews the HTTPS certificate. Files are in `deploy/`.

1. Create an Ubuntu 24.04 server with `deploy/setup.sh` as its launch script (adds swap, installs Docker, clones the
   repo to `/opt/scout`). Open ports 80 and 443, and point a DNS A record at its fixed IP.
2. Copy your `.env` to `/opt/scout/.env` with `scp` (keys never go in the repo).
3. `sudo /opt/scout/deploy/up.sh your.domain`. Run it again to update after a push.

One long-lived server suits the agent: a brief takes 1 to 3 minutes and a paused run must resume in the same process
(or from its checkpoint on disk), which short-lived serverless functions do not offer. On a public link,
`SCOUT_RUNS_PER_DAY` and `SCOUT_RUNS_PER_IP_HOUR` cap new runs so the API bill stays small (40 and 5 in the deploy).

## The graph

```mermaid
graph TD
    START([start]) --> load_prefs
    load_prefs --> assess_clarity
    assess_clarity -. unclear .-> clarify[["clarify ⏸ interrupt()"]]
    clarify --> assess_clarity
    assess_clarity -. clear .-> plan_search
    plan_search --> review_plan[["review_plan ⏸ interrupt()"]]
    review_plan --> scout
    scout -. tool calls .-> tools["tools: count_postings, search_jobs"]
    tools -. under step limit .-> scout
    scout -. done .-> screen
    tools -. step limit .-> screen
    screen -. "too few, < 2 retries" .-> broaden
    broaden --> scout
    screen -. enough .-> pay_search["pay_search: more ads that show a salary"]
    pay_search -. "Send × N" .-> extract_batch
    screen -. none relevant .-> gather_market
    extract_batch --> gather_market
    gather_market --> compute_stats
    compute_stats --> write_brief
    write_brief --> verify_brief
    verify_brief -. "numbers or words wrong, up to 2 rewrites" .-> write_brief
    verify_brief -. ok .-> finalize
    finalize --> save_prefs --> END([end])
```

| Node | What it does | LLM? |
|---|---|---|
| `load_prefs` | Reads saved currency/country for this user from the LangGraph **Store** (long-term memory) | – |
| `assess_clarity` | Parses the request (+ answers so far) into `HiringRequest`; decides whether to ask | Claude |
| `clarify` | **Pause 1**: `interrupt()` with 1–3 questions; resumed with `Command(resume=answers)`. The dashboard also asks the level (junior / mid / senior / lead / any) when the request does not say | – |
| `plan_search` | Title variants, place, radius, date window, fallback area/titles | Claude |
| `review_plan` | **Pause 2**: approve or edit the plan before any API call (skippable) | – |
| `scout` ⇄ `tools` | The model decides which tool calls to make (probe counts, fetch, in parallel), bounded to 6 turns | Claude + tools |
| `screen` | Removes re-posts, then judges relevance on **unique titles** (60 titles, not 300 postings) | Claude |
| `broaden` | Widen dates and radius, then titles and area. At most twice | – |
| `pay_search` | Asks Adzuna for ads that **show a salary** (same titles and place), for the pay figures only; looks back 90 days if 30 give under 20 salaries | Claude (title check) |
| `extract_batch` × N | Per-posting facts in batches of 25, **in parallel via `Send`** | Claude |
| `gather_market` | Public data around the job ads: trend, official pay, tools asked for, developer pool | – |
| `compute_stats` | Every number, in Python | – |
| `write_brief` | Draft from the stats table, citing stat ids | Claude |
| `verify_brief` | Checks every number against the table, then words against numbers (one small LLM call) | – |
| `finalize` / `save_prefs` | Assemble the brief + Markdown; remember preferences | – |

### Routing decisions (all conditional edges in the graph)

1. **Request clear?** `assess_clarity → clarify | plan_search`. After 2 rounds of vague answers it stops asking,
   takes the most likely reading and records it as an assumption.
2. **Enough postings?** `screen → broaden | pay_search | gather_market`. "Enough" = 30 *relevant* postings
   (not raw hits). At most 2 broadening steps, then continue and say so in the brief. `pay_search` then fans out
   extraction in parallel (`Send`) over the matching ads plus the extra ads with pay.
3. **Numbers correct?** `verify_brief → write_brief | finalize`.

### State

Defined in [`src/scout/state.py`](src/scout/state.py), every field commented. In short: the request and its
clarification log; the plan; the scout's own message list; `postings` keyed by Adzuna id (a merge reducer, so
de-duplication across searches is free); the relevant ids; per-posting `facts` (an add reducer, so the parallel
batches merge without coordination); the stats table; the draft and the final brief; and `errors` for anything handled.

### Design decisions worth knowing

- **Tools write to state.** `search_jobs` returns a `Command` that puts postings straight into state; the model
  sees one summary line per search. Hundreds of postings never enter its context.
- **Adzuna's predicted salaries are excluded.** Adzuna fills in an *estimated* salary when a posting has none
  (`salary_is_predicted=1`). Counting those would inflate "share that disclose pay" and pull the median toward
  Adzuna's own model.
- **Pay is normalised in Python**: period from the posting text when stated, otherwise from magnitude with
  per-currency thresholds (USD 45 → hourly); annualised; implausible values dropped and counted.
- **Skills** are counted once per posting, with spelling variants merged ("Postgres" → "PostgreSQL").
- **Confidence tags** (rules in [`confidence.py`](src/scout/analysis/confidence.py)): High needs ≥30 postings and
  consistent evidence (pay IQR/median ≤ 0.5, skill share ≥ 25%); Medium ≥10; Low below. An insight takes the weakest
  tag of the stats it cites.
- **Hiring outlook** is a scorecard of proxies (posting freshness, employer spread, seniority asked, volume, pay spread)
  shown in the brief, so a CSM can see why and disagree ([`outlook.py`](src/scout/analysis/outlook.py)).
- **Structured output** uses Claude's native JSON-schema mode (`with_structured_output(..., method="json_schema")`).
  Current Claude models reject forced tool choice, which LangChain's default method needs. A schema error is retried
  once with the error shown to the model; then a rule-based fallback takes over.
- **Failures never crash a run**: jobs-API calls retry with exponential backoff (429/5xx/timeouts), then the error is
  recorded and the run continues with what it has; every LLM step has a deterministic fallback.
- **Checkpointer is SQLite**, so a paused run survives a server restart or a browser refresh.

### Pay figures

Most job ads hide pay: in India about 5% show a salary, so 274 matching ads gave only 13 salaries, mostly senior.
Three rules fix that without skewing anything else ([`pay_search`](src/scout/nodes/search.py), [`salary.py`](src/scout/analysis/salary.py)):

- **An extra search for ads that show a salary** (Adzuna's salary filter), same titles and place. Those ads feed
  the pay figures only; counts, competitors, skills and "share of ads showing pay" still come from the main ads.
  Software Engineer, India: 13 salaries became 113. If 30 days give fewer than 20 salaries it looks back 90 days.
- **At most 5 salaries per company** (its newest), so one company posting the same job 25 times cannot set the rate.
- **The level the recruiter hires for**: asked in the dashboard, used only to pick which pay to lead with. With 10+
  salaries at that level, the KPI, salary band, budget advice, slides and PDF show that level's pay, with the
  all-level figure next to it; with fewer, they say so and show all levels. The search itself stays wide.

Every pay panel says where its salaries came from. Adzuna's own salary guesses are never counted.

### Big markets

Adzuna sorts ads newest first, and we read a few hundred. For Software Engineer, India it has 5,151, so the ads we
read reach back only a day or two and "new this week" looked like 98% (and the weekly trend said +25300%). When a
search stops before the end ([`search_jobs`](src/scout/tools/jobs.py) records the oldest date it reached), the
[`gather_market`](src/scout/nodes/analyse.py) step asks Adzuna for count-only totals for the last 7, 14, 21 and 28
days. The weekly bars and the share posted this week come from those counts, for all ads with the biggest title
(not checked one by one); the typical ad age is left out. The dashboard and the brief say so.

## Data sources

All free. Job ads from every board go into one evidence set; the same ad on two boards counts once, and a salary is
kept only if it is in the country's own currency.

| Source | Key (`.env`) | Gives | Covers |
|---|---|---|---|
| [Adzuna](https://developer.adzuna.com) | `ADZUNA_APP_ID`, `ADZUNA_APP_KEY` | job ads (main source) | 19 countries |
| [Jooble](https://jooble.org/api/about) | `JOOBLE_KEY` (`JOOBLE_HOST` for a country site) | job ads from many sites | strongest in the US: a jooble.org key searches the US site, so elsewhere only ads that name the city are kept |
| [Reed](https://www.reed.co.uk/developers/jobseeker) | `REED_KEY` | job ads with salaries and **how many people applied** | UK |
| [USAJOBS](https://developer.usajobs.gov) | `USAJOBS_KEY`, `USAJOBS_EMAIL` | government job ads | US |
| [Arbeitnow](https://www.arbeitnow.com/blog/job-board-api) | none | job ads (a feed we filter by title and place) | Germany and nearby, some UK |
| [Remotive](https://remotive.com/remote-jobs) | none | remote job ads (small free feed, about a dozen jobs) | remote |
| [Indeed Hiring Lab](https://github.com/hiring-lab/job_postings_tracker) | none | trend of job ads since 2020, by job family, state or city | US, UK, CA, AU, DE, FR, IE, ES, IT, NL |
| [US BLS (OEWS)](https://www.bls.gov/oes/) | `BLS_KEY` optional (higher daily limit) | official yearly pay and number employed, metro / state / US | US |
| [O*NET](https://services.onetcenter.org/) | `ONET_KEY` | software and tools ads for the occupation ask for; better job-title matching for BLS | US |
| [GitHub user search](https://docs.github.com/en/rest/search/search#search-users) | `GITHUB_TOKEN` optional | developers who list the city, by language: a rough supply signal | software jobs, any city |

The public numbers become stats with ids starting `ext:`, so the number checker treats them like every other
number. The 12-month trend of job ads feeds the difficulty score. How many people applied (Reed) is shown but not
scored, because Reed counts only applications made through Reed.
`SCOUT_SOURCES_OFF=remotive,github` turns sources off. `SCOUT_JOBS=live` runs on real data even without an Adzuna
key (the other boards only). A source that fails is listed as failed; the brief is still written.

## Repository layout

```
src/scout/
  graph.py         the StateGraph; read this first
  state.py         typed state, every field explained
  schemas.py       all Pydantic models (LLM outputs and the brief)
  nodes/           intake.py · search.py · analyse.py · write.py
  tools/           jobs.py (LangChain @tool) · adzuna.py (client, retries, cache, chaos) · synthetic.py
                   boards.py (Jooble, Reed, USAJOBS, Arbeitnow, Remotive) · market.py (Hiring Lab, BLS, O*NET, GitHub)
  analysis/        salary.py · skills.py · demand.py · confidence.py · outlook.py · stats.py  (pure Python)
  verify.py        the number checker
  brief.py         final assembly, Markdown, template fallback
  prompts.py       all prompt text
  offline.py       rule-based stand-ins for each LLM step (offline mode and fallbacks)
  api.py · cli.py  dashboard server and command line
web/               dashboard: index.html, app.js, style.css (no build step)
scripts/           make_samples.py · scorecard.py
deploy/            docker-compose.yml · Caddyfile · setup.sh · up.sh (one-server deploy)
samples/           sample runs (brief.json, brief.md, transcript.md)
docs/WRITEUP.md    one-page write-up
```

## Samples

`samples/` holds three live runs (real job ads, Claude Haiku 5.5): `01_clear_data-analyst-bangalore`,
`02_ambiguous_engineer-texas` (shows the clarifying questions) and `03_niche_underwater-welder-aberdeen` (shows
broadening and the no-matching-ads path). Regenerate with `uv run python scripts/make_samples.py` (needs keys).
`--offline` writes a synthetic run to `runs/offline/` for testing only; it is not committed.

## Known limitations

- **Adzuna descriptions are cut to ~500 characters**, so skill counts are a lower bound; skills further down a
  posting are missed. Skill insights rarely reach High confidence for this reason.
- **Postings measure demand, not supply.** The hiring outlook is mostly demand-side. The only supply signals are how
  many people applied (Reed, UK only) and GitHub users per city (software only, and most are not job seekers). The
  score has not been validated against real time-to-hire data.
- **Public data is coarser than the ads**: Hiring Lab trends are by job family and country (some states and cities),
  not by exact title; BLS pay is a year or more old and its occupations are broader than job titles (data analysts
  sit under "Data Scientists"). Without an O*NET key, the title is matched to an occupation by a small built-in list.
- **Near-duplicate rule** (same title + employer + place = one job) can merge two genuine openings at one employer.
- **Pay period inference** by magnitude can misread unusual figures; the plausibility band only catches the worst.
- **Relevance screening** is an LLM judgement at the edges ("Analytics Engineer" for "Data Analyst").
- **Coverage** follows Adzuna's 19 countries; elsewhere the agent asks for a supported location. Market data covers
  fewer places (see Data sources); India, for example, gets job ads only.
- **Voice** needs a Chromium browser and mic permission; typing is the fallback.
- Offline mode uses **synthetic data and rules**, only for trying the app and for tests. Run notes always state the
  data source and whether an LLM was used.
