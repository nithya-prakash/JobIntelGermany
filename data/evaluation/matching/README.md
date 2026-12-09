# Matching benchmark

- `queries.jsonl`: 30 synthetic skill-list queries (15 dev, 15 test), not real or consented candidates.
- `pool_provenance.json`: for every query, the matcher's top 10 and 10 seeded random postings. Both were produced by the October version of `rank_jobs` and a seeded sample.
- `pool_sheet.jsonl`: the pooled pairs, shuffled and shown without scores to one judge, graded 0 (irrelevant), 1 (weak), 2 (good) or 3 (excellent).

`gjmi score-matching` reports P@10, MRR, pooled recall@10 and graded NDCG@10 for the matcher and the random baseline, with bootstrap intervals, and refuses with fewer than 20 fully judged queries. Grade >= 2 counts as relevant. Recall is relative to the judged pool only. A query's `source_job_id`, if set, must not appear in its own pool.
