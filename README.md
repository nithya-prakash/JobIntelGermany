# German Job Market Intelligence

[![CI](https://github.com/nithya-prakash/JobIntelGermany/actions/workflows/ci.yml/badge.svg)](https://github.com/nithya-prakash/JobIntelGermany/actions/workflows/ci.yml)
![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-blue)
![License MIT](https://img.shields.io/badge/license-MIT-green)

A reproducible pipeline over 342,058 German job ads (Stepstone, 2023). It cleans and deduplicates a published snapshot, extracts skills with an explainable German/English lexicon (plus optional spaCy lemma and NLTK stem passes), ranks postings against a skill profile or a CV, and exports a star schema for Power BI and a workbook for Excel. Python, DuckDB SQL, PyArrow, Pydantic, spaCy, NLTK, openpyxl. A local research prototype, not a hiring tool.

![In the browser, in real time: tick Python and SQL and paste a short German CV; after Match, the eight skills found in the German text are ticked too, and the top postings show their score, the skills they share with the profile and the ones it lacks; the most common missing skill, NumPy, is ticked and the ranking changes](docs/img/demo.gif)

*Recorded in Chrome against this version in real time, with no cuts or speed-up; each match over all 342,058 ads takes about 1.5 s on a laptop. Posting titles, employers and locations are replaced with placeholders in this recording because the ad text's redistribution rights are unreviewed; the real page shows them.*

## Results

All rows were re-run on this version in December 2026, on the same archive as the October results (SHA-256 `505d0a3e…`). Ingestion, extraction and both benchmarks came out identical, down to the hash of the written Parquet file.

| What | Result | Read with |
| --- | --- | --- |
| Ingestion | 342,452 rows read, 394 duplicates removed, 342,058 written, 4,408 phone numbers redacted; the Parquet file is byte-identical on every rebuild | One historical source |
| Skill extraction (63 skills) | Test split (106 ads): precision 0.949, recall 0.640, F1 0.765 (95% CI 0.70 to 0.82). Dev (74 ads): 0.941, 0.714, 0.812 | Gold labels are LLM-annotated and LLM-adjudicated; one human annotated 80 of the 180 ads (Cohen's kappa 0.51 with the LLM) |
| Skill extraction with the spaCy lemma pass (`--lemmas`) | Test split: precision 0.950, recall 0.657, F1 0.777 (95% CI 0.72 to 0.82). Dev: 0.943, 0.732, 0.824 | Tuned on dev only; test scored once. Adds 2 of the 32 misses on dev and no false positives; the intervals overlap with the exact pass |
| Skill extraction with the NLTK stem pass (`--stems`) | Test split: precision 0.933, recall 0.714, F1 0.809 (95% CI 0.76 to 0.85). Dev: 0.888, 0.777, 0.829 | Not tuned; scored once. The best F1 here, but it buys recall with false positives: *agilen*, *problemlos* and the name *Springer* stem like Agile, problem solving and Spring. The intervals overlap with both rows above |
| Matching, judged rankings | P@10 0.853 vs 0.143 for random (95% CIs 0.80 to 0.91 and 0.10 to 0.19); MRR 0.950 vs 0.308 | 30 synthetic skill-list queries, one judge; rankings stored when the pool was judged, with an earlier version of the skill list |
| Matching, today's matcher | P@10 at least 0.747 (at most 0.863), MRR 0.950; 35 of its 300 top-10 jobs were never judged and count as irrelevant | Same grades as above |
| Power BI export | 342,058 ads, 357,681 ad-skill rows, 3,841 city-skill rows, 1,041 skill pairs | Derived fields only, no ad text |
| Excel export | One workbook from the same tables: skill demand with a bar chart, skill share per city as a PivotTable-ready table, skill pairs; about 2 seconds | Derived fields only, no ad text |

## Honest reading

- The match score is taxonomy overlap, not suitability or hiring probability. "Skills not in your profile" are skills found in the ad text, not verified requirements.
- Extraction is precise but misses about a third of skills: it cannot tell `required` from `mentioned`, misses skills outside the 63-skill list, and does badly on ads where it found nothing at first (F1 about 0.4 on that stratum).
- The gold labels were not independently reviewed by humans, and the matching queries are synthetic skill lists judged by one person, so both benchmarks describe this label set, not real users.
- The judged matching pool was built before the skill list was last changed. Today's matcher returns on average 8.8 of the same 10 jobs per query; the jobs it now ranks that were never judged are why its P@10 is given as a range.

## Quickstart

Requires Python 3.12+ and [uv](https://docs.astral.sh/uv/). The download is about 325 MB and the whole pipeline takes about 4 minutes on a laptop.

```bash
uv sync --extra dev
uv run python scripts/download_dataset.py    # pinned Mendeley archive, checksummed, git-ignored
uv run gjmi ingest                           # archive -> redacted, deduplicated Parquet + DuckDB
uv run gjmi extract                          # skill sidecar for every ad
uv run gjmi score-skills                     # extraction benchmark
uv run gjmi score-matching                   # matching benchmark (the judged part needs no data)
uv run gjmi export-bi                        # star schema for Power BI, see docs/powerbi.md
uv run gjmi export-excel                     # data/processed/skill_demand.xlsx
uv run gjmi demo                             # http://127.0.0.1:8765
uv run gjmi match --profile profile.json     # {"skill_ids": ["python", "sql"]}
uv run gjmi match --cv my_cv.txt             # the CV text stays in memory
```

Checks: `uv run pytest && uv run ruff check . && uv run mypy src scripts`.

## How it works

Ingestion streams the archive, validates each ad against a Pydantic schema, redacts email and phone patterns, deduplicates by URL and writes Parquet plus a DuckDB view, then re-checks the output with DuckDB (row counts, field coverage, no contact patterns left). Extraction uses a token trie with longest-match resolution, case-sensitive aliases where case matters (`REST`, so the German word *Rest* does not count) and an exclusion list for false friends (for example `communication protocols`). The optional lemma pass (`uv sync --extra lemmas`, then `--lemmas` on `extract` or `score-skills`) runs spaCy's small German model and matches the lemmas against the aliases that are already base forms, so `Kommunikationsfähigkeiten` finds the alias `Kommunikationsfähigkeit`. English aliases are left out of it, because the German model turns `agile` into `agil` and would then match every *agiles Unternehmen*. It adds matches and never removes them, and it is slow: about 60 ads a second on one core, so about 100 minutes for the whole archive. The optional stem pass (`uv sync --extra stems`, then `--stems`) is the cheap baseline for it: NLTK's German Snowball stemmer cuts the ad and every alias to stems, English ones included, so it also turns *agiles* into the skill Agile. It runs at about 2,500 ads a second, about 2 minutes for the whole archive, and scores higher than the lemma pass on this label set. Matching scores each posting by the harmonic mean of candidate-skill precision and job-skill coverage. The Power BI export builds the star schema with DuckDB SQL. Everything is deterministic and runs locally on the CPU.

| File | What is in it |
| --- | --- |
| `src/german_job_market/ingestion.py`, `normalization.py`, `schema.py`, `quality.py` | streaming ingestion, redaction, deduplication, output checks |
| `src/german_job_market/skills.py`, `skill_pipeline.py`, `configs/skill_taxonomy.toml` | bilingual lexicon extractor and the 63-skill list |
| `src/german_job_market/lemmas.py` | optional spaCy lemma pass |
| `src/german_job_market/stems.py` | optional NLTK stem pass, a cheaper baseline for the lemma pass |
| `src/german_job_market/matching.py`, `demo.py` | skill-overlap ranking with gap evidence; the local web page |
| `src/german_job_market/benchmark.py`, `data/evaluation/` | both benchmarks and their labels (IDs and labels only, no ad text) |
| `src/german_job_market/bi_export.py`, `docs/powerbi.md` | Power BI star schema |
| `src/german_job_market/excel_export.py` | Excel workbook |
| `src/german_job_market/cli.py` | the `gjmi` command |
| `reports/` | measured outputs from the last run |

## Data

Mendeley Data dataset [10.17632/wnt24rfrwz.2](https://doi.org/10.17632/wnt24rfrwz.2), German Stepstone ads collected May to June 2023, listed as CC BY 4.0. Attribution: Kapa, Matthias. "Scraping German Online Job Advertisements to Analyse AI Skill Demand." Mendeley Data, v2. This project uses only that published snapshot and does not scrape any site. Raw and processed data are git-ignored; the upstream rights chain for the ad text has not been independently reviewed, so do not publish ad text or the generated Parquet. See [`docs/data_rights.md`](docs/data_rights.md) and, for the risks of using this for hiring, [`docs/responsible_ai.md`](docs/responsible_ai.md).

## Limitations

- One historical source, focused on AI-skill demand; collection dates are not posting dates, so this is not a current market census.
- The extractor cannot match words without boundaries (`NLPFundierte`) and does not separate requirements from responsibilities. Most misses left on dev are synonyms the skill list does not have (`Teamgeist`, `kommunikativ`, `Kommunikationsgeschick`); adding them is a new skill-list version, which also needs the extraction and matching benchmarks re-run.
- Do not use this for employment decisions. The demo has no authentication, rate limiting or retention policy and must stay local.

## Project history

The October 2026 version (still in the git history) was about 5,400 lines of Python. On top of what is here, it had readiness audits for salary prediction, translation, LLM fine-tuning and model serving (each concluded that the labels or models needed did not exist), skill co-occurrence embeddings with clustering, a weekly trend report, annotation and judging pages, and eleven separate commands. In December 2026 it was cut to about 2,100 lines that keep everything behind the results above, which were re-run on this version.

## License

MIT. Data attribution above; dataset terms apply to the data.
