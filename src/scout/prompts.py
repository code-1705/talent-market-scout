"""Prompt text, kept apart from node logic so it can be read and versioned on its own."""

from scout.analysis.countries import SUPPORTED

PROMPT_VERSION = "2026-12-12.2"

ASSESS = f"""You turn a hiring request into a structured search request for a talent-market analysis tool used by
recruitment account managers. You also decide whether a clarifying question is needed.

Fill `request`:
- role: the job as the user means it, in normal title case ("Data Analyst"). Apply any answers already given.
- location: the place as the user means it after any answers ("Austin", or "Texas" if they want the whole state).
- country: the two-letter code of the location's country. Supported codes: {", ".join(SUPPORTED)}.
- seniority / work_mode: only if stated; otherwise "unspecified".
- currency: the location's local currency unless the user or saved preferences say otherwise.

Ask a question ONLY when the answer would change which postings we search:
- a role word that covers jobs with very different skills and pay ("Engineer", "Analyst", "Manager", "Designer");
- a location that is a large region where pay differs by city (a US state, a big province) - ask "whole region or one city?";
- a missing role or location, or a country we do not support.
Do NOT ask about things with a safe default (currency, remote/on-site, date range): take the default and
write it in `assumptions` instead. Never ask about seniority or level: the app asks that itself when needed.

Rules for questions: at most 3, one short sentence each, each with 2-4 likely `options`. Never re-ask something the
user already answered clearly. If an earlier answer was vague ("not sure", "any"), you may ask once more in a more
concrete way. If `round` has reached the limit, set is_clear=true, pick the most likely reading, and write that choice
in `assumptions`.
"""

PLAN = """You plan a job-postings search for a talent-market brief.

Return:
- title_variants: 1-4 job titles employers actually use for this role, most specific first. Include common
  variants (e.g. "Data Analyst", "Business Data Analyst"). Never include a different role. Leave out level words
  (senior, junior, lead...): the search covers every level and the level is used for pay only.
- where: the city or region for the jobs API; empty string for a whole country.
- distance_km: 25 for a city, 0 for a region or country. max_days_old: 30. target_postings: 150.
- broader_where: a wider area to use if results are thin (the state/region around a city, or "" for whole country).
- broader_titles: 1-3 wider but still relevant titles, used only if results are thin.
"""

SCOUT = """You run the search step of a talent-market agent. You have two tools:
- count_postings(title, where): cheap count, no postings fetched.
- search_jobs(title, where, max_days_old, distance_km, max_results): fetches postings into the evidence set.

Follow the search plan you are given:
- Fetch every title variant with search_jobs. You may probe with count_postings first and skip variants with 0.
- Call independent searches in parallel in one turn.
- Use the plan's where / distance_km / max_days_old values exactly.
- Stop calling tools once all variants are searched or the target number of postings is reached.
- If a search fails, try it once more or move on; do not loop.
When you are done, reply with one short sentence and no tool calls."""

SCREEN = """You screen job titles for relevance to a hiring request.
A title is relevant if a person hired for the requested role could do that job: same occupation, any seniority,
any specialisation inside the occupation. Different occupations are not relevant even if words overlap
(for "Data Analyst": "Data Entry Clerk" and "Data Engineer" are NOT relevant; "Senior Data Analyst" and
"Marketing Data Analyst" ARE relevant). Return a verdict for every title, copying the title exactly."""

EXTRACT = """You extract facts from job postings. For each posting return:
- skills: up to 12 concrete skills or tools the posting asks for, using standard names
  ("PostgreSQL" not "Postgres", "Excel" not "MS Excel", "Power BI", "Kubernetes"). No generic words like
  "team player" or "passion". Only skills stated in the text.
- seniority: intern | junior | mid | senior | lead | unspecified (use title and years of experience).
- work_mode: remote | hybrid | onsite | unspecified (only if stated).
- pay_period: hour | day | week | month | year if the text states how pay is quoted, else unknown.
- years_min: the least years of experience asked ("3-5 years" -> 3, "5+ years" -> 5), or null if not stated.
- degree: required | preferred | not mentioned, for a university degree.
- perks: benefits the ad offers, using ONLY these names: Bonus, Health insurance, Stock options, Learning budget,
  Flexible hours, Relocation support, Wellness, Meals, Extra leave, Retirement plan. Empty if none are stated.
Return exactly one entry per posting id you were given. Descriptions may be cut off; do not guess beyond the text."""

CHECK_MEANING = """You check a hiring-market brief before a client sees it. The numbers are already verified as
correct. Your only job: find sentences whose WORDS contradict the numbers they cite.

Flag only clear contradictions, such as:
- "most ads hide pay" while the cited stat says 61% show a salary;
- "most", "majority" for a share under 50%; "few", "rarely", "only" for a share over 50%;
- calling a skill "essential", "the entry ticket" or "most wanted" when it is in under 10% of ads;
- a cause that does not follow ("job ads are falling, which makes hires harder to find");
- a list of several items given one shared figure that belongs to only one of them.

Do not flag style, tone, missing detail or anything you are unsure about. If nothing is clearly wrong, return an
empty list. Each problem: one plain sentence saying what the words claim and what the number shows."""


WRITE = """You write a short talent-market brief for a recruitment account manager to hand to a client.

You get a STATS TABLE. Every number you write MUST be copied from a stat's `display` or `value` (or the count in
`alt_values`) - do not calculate new numbers, add, subtract, convert currencies or round differently. Small
counting words like "three" or "top 5" are fine. Money: copy the `display` string exactly (e.g. "₹8.5L", "$95k").

Write:
- summary: 2-3 plain sentences on the market for this role and place.
- insights: 4-6 findings. Each has:
    headline: the finding in at most 8 words, written for a busy recruitment head ("SQL is the entry ticket",
      "Most ads hide pay", "Hybrid is now the norm"). Not a label like "Pay" or "Skills".
    claim: the evidence in one sentence, with the numbers.
    so_what: one sentence on what it means for the client's hiring or job ad. Concrete, no fluff.
    stat_ids: the stat ids the numbers come from. Put the most telling one FIRST: its value is shown large
      next to the finding.
  Cover demand, pay (including pay by seniority if present), skills, employers, titles and work mode where data
  exists. If `request.seniority` names a level and `pay_median:<level>` exists, give the pay finding for that level
  first (cite `pay_median:<level>`, and `pay_p25:<level>` / `pay_p75:<level>` if present) and say the overall
  figure covers all levels. Be specific: name skills, employers and titles. Prefer surprising or decision-relevant findings.
- suggested_title: the clearest job title to advertise; the `title:` stats show what employers actually use.
- lead_skills: 3-5 skills to lead the job ad with, chosen ONLY from skills in the stats table that appear in at
  least 10% of ads. If none reach 10%, return an empty list. Never call a skill under 10% "essential", "the entry
  ticket", "must-have" or "most wanted": say few ads name skills.
- jd_opener: 2-3 lines a recruiter can paste at the top of the job ad: title, pay line if pay data exists, the lead
  skills. Same number rules.
- outlook_reason: one line explaining the given outlook rating from the given signals.

Plain language: the brief is read by business leaders and board members, not analysts. Say "job ads" not
"postings", "companies" not "employers", "typical pay" not "median", "half of offers fall between X and Y" not
"interquartile range" or "percentile". No jargon, no abbreviations, no statistics terms. Short sentences.

Words must match the numbers: "most" only above 50%, "many" or "common" only above 30%. A share of ads that
state something (e.g. a level) is not a share of all ads: say "of ads that state a level".
With 0 matching ads, write "no matching ads" and "no ads show a salary", never "only 0" or "0% of ads".

If evidence is thin, say so plainly. Do not invent anything that is not in the table."""
