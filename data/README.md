# Data handling

`raw/` holds the downloaded snapshot and `processed/` everything derived from it (`jobs.parquet`, `jobs.duckdb`, the `job_skills.parquet` sidecar and the Power BI tables). Both are ignored by Git: do not publish or commit job-ad text. Ingestion keeps only canonical fields, drops unrecognised source fields and redacts email and phone patterns; `reports/ingestion_quality.json` records the dataset DOI, licence, archive checksum and QA results without copying ad text.

`evaluation/` holds the benchmark labels. They contain job IDs, skill IDs, labels and grades only, never ad text; the scorers join them to the local Parquet at run time.
