# Talent Market Scout: write-up

## Architecture

The agent is one LangGraph `StateGraph` with 17 nodes and three main routing decisions made by conditional edges:
**is the request clear?**, **are there enough relevant postings?**, and **does every number in the draft match the data?**
State is a typed dict ([`state.py`](../src/scout/state.py)) where each field has one writer. Two reducers do real work:
postings are merged by Adzuna id (de-duplication across searches for free), and per-posting facts are appended (so
parallel extraction batches merge without coordination).

The central choice is the split of labour: **the LLM reads and writes; Python counts and checks.** Claude extracts
facts per posting and writes the narrative, but every statistic is computed in plain Python and stored with an id
and the postings behind it. The writer may only use numbers from that table and must cite stat ids; a verifier then
re-reads the draft and rejects any number it cannot match. I chose this because the 20% "every number traces to real
postings" criterion can't be met by trusting a model to count 300 postings correctly.

Only one part is open-ended: the `scout` node, where Claude, with `count_postings` and `search_jobs` bound as tools,
decides which searches to run (probe first, run in parallel, stop when covered). It is bounded to six turns. Tool
results go **into state** via `Command`; the model sees one summary line per search, so its context stays small
however many postings arrive. Everything else is a fixed step, because fixed steps are easier to test and explain.

Relevance screening runs **before** the "enough?" decision and judges **unique titles** (about 60 for 300 postings),
so the decision counts relevant postings, not raw hits. Broadening follows a ladder: wider date window and radius,
then wider titles and area. Extraction always fans out with `Send` in batches of 25, so 200+ postings is not a special case.

Pay has its own path: most ads hide salary, so when too few show one, `screen` routes to `pay_search`, which fetches
ads that do. They feed pay figures only (never job, skill or employer counts), with at most 5 salaries per company.

## Human-in-the-loop

Two pauses, both `interrupt()`:
1. **Clarify** (`clarify` node). `assess_clarity` asks only when the answer would change which postings we search
   (a role word like "Engineer", a large region like "Texas", a missing or unsupported location). Safe defaults
   (currency, seniority) are taken and written down as assumptions instead. The answers resume the same thread with `Command(resume={id: answer})`, go into
   `qa_log`, and the graph goes **back to `assess_clarity`**, so a vague answer ("not sure") is re-assessed rather
   than trusted. After two rounds it stops asking and records its best reading. In the dashboard it also asks which
   level is being hired for when the request does not say, so pay can lead with that level's range.
2. **Plan review** (`review_plan`). Titles, place, radius and date window are shown before any API call; the user
   approves or edits. A bad edit is rejected and the original plan kept, with a note.

A SQLite checkpointer stores each step, so a paused run survives a server restart or browser refresh (tested). A
LangGraph `Store` remembers each user's country and currency across runs.

## Failure modes (honest)

- **Big markets are read from the newest ads only.** We read a few hundred ads, newest first; for "Software Engineer,
  India" (5,000+ ads) that is a day or two, which once produced a "+25,300%" weekly trend. Weekly bars and freshness
  now come from the board's own counts, and the brief says how far back the ads it read reach.
- **Skill counts are a lower bound.** Adzuna returns descriptions cut to about 500 characters. A skill listed near the
  bottom of a posting is missed. This is the weakest part of the brief.
- **The outlook is a proxy.** Postings show demand, not supply. "Hard to fill" means many fresh ads from many
  employers for senior people, not a measured time-to-hire.
- **Relevance at the edges** is a judgement call ("Analytics Engineer" for "Data Analyst"), and a wrong call shifts every number.
- **Pay period guessing** by size can misread odd figures (a high hourly contract rate read as a daily one).
- **The meaning check is itself an LLM.** After the number check, a second Haiku call flags sentences whose words
  contradict their numbers (it caught "Aberdeen is softer than the UK" when Aberdeen fell less). It can miss subtle cases.
- **Near-duplicate merging** can merge two real openings at one employer in one city.
- **The writer gets words wrong, not numbers.** Haiku at low effort called SQL "the entry ticket" at 8% of ads and
  wrote "most ads hide pay" when 61% showed it; the number check passed both. Fixes: lead skills need 10%+ of ads
  (in code), word rules in the prompt, a rule against "only 0", and the meaning check.
- **A checker failure falls back to a template.** The writer gets three tries; after that a plain rule-based brief
  is used. It is correct but flat. With Haiku at low effort this happens on some runs, most often on thin data. With
  no matching ads at all, the rules write the brief directly: there is nothing for the model to read.
- **The tests run offline** (synthetic data, rule-based stand-ins for Claude): they prove the graph, pauses, routing
  and arithmetic, not Claude's judgement. The three live samples in `samples/` show that.

## Deployment

Live on one AWS Lightsail server (Docker and Caddy, about $7 a month): a brief takes 1–3 minutes and a paused run must
resume from its checkpoint, which suits one long-lived process better than serverless. Caps on new runs limit API cost.

## What's next

- Fetch full descriptions where a publisher's terms allow it, to fix skill undercounting.
- Calibrate the outlook against real time-to-fill data from Joveo campaigns.
- Compare mode: two locations or two titles side by side, which is how CSMs actually advise clients.
- Track postings over time (weekly snapshots) to show trend, not just a snapshot.
