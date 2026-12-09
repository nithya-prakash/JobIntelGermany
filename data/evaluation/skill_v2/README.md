# Skill-extraction benchmark

`manifest.jsonl` lists 180 postings (seed 20261004, no ad text): 30 each of German/English x extractor-hit/no-hit (language guessed from stopwords, used only for sampling) plus 60 postings containing ambiguous tokens (Go, R, Spring, Excel). Dev/test (74/106) is a hash split on `job_id`.

`annotations/` has one line per posting, `{"job_id": ..., "annotator": ..., "skills": {"python": "required", "sql": "mentioned"}}`:

- `llm.jsonl`: all 180 postings, labelled by an LLM.
- `nithya.jsonl`: 80 of them, labelled by one human annotator (Cohen's kappa with the LLM labels: 0.51).
- `adjudicated.jsonl`: all 180 after an LLM resolved the disagreements. This is the gold the scorer uses.

`gjmi score-skills` scores the extractor against `adjudicated.jsonl`. The gold is not independently human-reviewed, so the scores are a benchmark of this label set, not ground truth. Tune only on `dev`; score `test` once per taxonomy version.
