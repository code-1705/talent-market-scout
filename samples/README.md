# Samples

Three **live runs** from 12–13 December 2026: real job ads (Adzuna, Jooble and the other free sources) and Claude
Haiku 5.5 at low effort for every LLM step. Each folder has the final brief as `brief.json` and `brief.md`, and
`transcript.md` with the questions the agent asked and the answers given.

| Folder | Request | Shows |
|---|---|---|
| `01_clear_data-analyst-bangalore` | Data Analyst, Bangalore | A clear request that goes straight through (59 job ads); the writer's first draft was sent back once by the checker |
| `02_ambiguous_engineer-texas` | Engineer, Texas | The clarifying pause: which kind of engineer, whole state or a city (answered: Software Engineer, Austin). Also a big market: 299 matching ads, weekly counts from the job board |
| `03_niche_underwater-welder-aberdeen` | Underwater Welder, Aberdeen | Too few postings: two broadened searches, then an honest "no matching ads" brief written by rules |

Regenerate with `uv run python scripts/make_samples.py` (needs `ANTHROPIC_API_KEY` and the Adzuna keys in `.env`).
Questions are answered by keyword matching so the runs are repeatable. Job ads change daily, so a new run gives
different numbers.
