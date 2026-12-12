# Samples

Each folder has the final brief as `brief.json` and `brief.md`, and `transcript.md` with the questions the agent
asked and the answers given.

| Folder | Request | Shows |
|---|---|---|
| `01_clear_data-analyst-bangalore` | Data Analyst, Bangalore | A clear request that goes straight through |
| `02_ambiguous_engineer-texas` | Engineer, Texas | The clarifying pause: which kind of engineer, whole state or a city |
| `03_niche_underwater-welder-aberdeen` | Underwater Welder, Aberdeen | Too few postings: two broadened searches, thin-evidence banner |

All three live in `offline/`. Regenerate with `uv run python scripts/make_samples.py --offline`, or without
`--offline` for live runs (needs keys in `.env`).

`offline/` holds the three requests run with **synthetic data and no LLM** (`--offline`). They show the shape
of the output and the control flow only; the numbers are not real.
