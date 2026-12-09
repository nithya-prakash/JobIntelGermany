"""Skills-only candidate-to-job retrieval with explicit overlap explanations."""

from __future__ import annotations

import heapq
from pathlib import Path
from typing import Any, cast

import duckdb

from german_job_market.skills import SkillTaxonomy, extract_skill_spans


def _required_row(result: Any) -> tuple[Any, ...]:
    row = result.fetchone()
    if row is None:
        raise ValueError("expected query to return one row")
    return cast(tuple[Any, ...], row)


def _ranking_key(record: dict[str, Any]) -> tuple[float, float, str]:
    return (
        -record["score_components"]["harmonic_f1"],
        -record["score_components"]["job_skill_coverage"],
        record["job_id"],
    )


def _attach_gap_evidence(
    ranked: list[dict[str, Any]], jobs_path: Path, taxonomy: SkillTaxonomy, width: int = 60
) -> None:
    """Add occurrence counts and up to two short context snippets per unmatched job skill."""
    connection = duckdb.connect()
    try:
        rows = connection.execute(
            "SELECT job_id, title, description FROM read_parquet(?) "
            "WHERE job_id IN (SELECT unnest(?))",
            [str(jobs_path), [record["job_id"] for record in ranked]],
        ).fetchall()
    finally:
        connection.close()
    texts = {row[0]: " ".join(v for v in (row[1], row[2]) if v) for row in rows}
    for record in ranked:
        text = texts.get(record["job_id"], "")
        spans = extract_skill_spans(text, taxonomy)
        for item in record["not_found_in_candidate_profile"]:
            found = spans.get(item["skill_id"], [])
            item["occurrences_in_ad"] = len(found)
            item["snippets"] = [
                text[max(0, a - width) : b + width].replace("\n", " ").strip() for a, b in found[:2]
            ]


def rank_jobs(
    candidate_skill_ids: list[str],
    jobs_path: Path,
    skills_path: Path,
    taxonomy: SkillTaxonomy,
    top_k: int = 10,
    exclude_job_ids: set[str] | None = None,
    input_mode: str = "structured_skill_ids",
) -> dict[str, Any]:
    """Rank jobs with harmonic mean of candidate precision and job skill coverage."""
    if top_k < 1:
        raise ValueError("top_k must be at least 1")
    for path in (jobs_path, skills_path):
        if not path.is_file():
            raise FileNotFoundError(path)
    if not candidate_skill_ids:
        raise ValueError("candidate has no recognized skills")

    unknown_candidate_ids = sorted(set(candidate_skill_ids).difference(taxonomy.by_id))
    if unknown_candidate_ids:
        raise ValueError(f"candidate has skill IDs missing from taxonomy: {unknown_candidate_ids}")
    candidate_ids = set(candidate_skill_ids)
    candidate_order = [skill.id for skill in taxonomy.skills if skill.id in candidate_ids]
    excluded_ids = exclude_job_ids or set()
    skill_by_id = taxonomy.by_id

    connection = duckdb.connect()
    try:
        job_columns = {
            row[0]
            for row in connection.execute(
                "DESCRIBE SELECT * FROM read_parquet(?)", [str(jobs_path)]
            ).fetchall()
        }
        if missing := {
            "job_id",
            "title",
            "source_url",
            "company",
            "location",
            "remote_type",
            "employment_type",
        }.difference(job_columns):
            raise ValueError(f"job input missing required columns: {sorted(missing)}")
        skill_columns = {
            row[0]
            for row in connection.execute(
                "DESCRIBE SELECT * FROM read_parquet(?)", [str(skills_path)]
            ).fetchall()
        }
        if not {"job_id", "skill_ids"}.issubset(skill_columns):
            raise ValueError("skill input must have job_id and skill_ids columns")

        job_rows = int(
            _required_row(
                connection.execute("SELECT count(*) FROM read_parquet(?)", [str(jobs_path)])
            )[0]
        )
        sidecar_rows, unique_sidecar_ids = _required_row(
            connection.execute(
                "SELECT count(*), count(DISTINCT job_id) FROM read_parquet(?)",
                [str(skills_path)],
            )
        )
        if int(sidecar_rows) != job_rows or int(unique_sidecar_ids) != int(sidecar_rows):
            raise ValueError("job/skill sidecar is not one-to-one")

        result = connection.execute(
            """SELECT j.job_id, j.title, j.source_url, j.company, j.location,
                      j.remote_type, j.employment_type, s.skill_ids
               FROM read_parquet(?) AS j
               JOIN read_parquet(?) AS s USING(job_id)
               """,
            [str(jobs_path), str(skills_path)],
        )
        reader = result.to_arrow_reader(batch_size=8192)
        counts = {
            "postings_scanned": 0,
            "postings_with_skills": 0,
            "postings_with_candidate_overlap": 0,
            "postings_excluded_by_id": 0,
        }
        corpus_skill_counts = {skill_id: 0 for skill_id in skill_by_id}
        unknown_job_skills: set[str] = set()

        def matching_records() -> Any:
            for batch in reader:
                for row in batch.to_pylist():
                    counts["postings_scanned"] += 1
                    job_id = row["job_id"]
                    if job_id in excluded_ids:
                        counts["postings_excluded_by_id"] += 1
                        continue
                    raw_skill_ids = row["skill_ids"] or []
                    unknown_job_skills.update(
                        skill_id for skill_id in raw_skill_ids if skill_id not in skill_by_id
                    )
                    job_skill_ids = set(raw_skill_ids).intersection(skill_by_id)
                    if not job_skill_ids:
                        continue
                    counts["postings_with_skills"] += 1
                    for skill_id in job_skill_ids:
                        corpus_skill_counts[skill_id] += 1
                    matched_ids = candidate_ids.intersection(job_skill_ids)
                    if not matched_ids:
                        continue
                    counts["postings_with_candidate_overlap"] += 1
                    precision = len(matched_ids) / len(candidate_ids)
                    coverage = len(matched_ids) / len(job_skill_ids)
                    harmonic_f1 = (
                        2 * precision * coverage / (precision + coverage)
                        if precision + coverage
                        else 0.0
                    )
                    missing_ids = job_skill_ids.difference(candidate_ids)
                    matched_skills = [
                        {"skill_id": skill_id, "label": skill_by_id[skill_id].label}
                        for skill_id in candidate_order
                        if skill_id in matched_ids
                    ]
                    gap_skills = [
                        {
                            "skill_id": skill_id,
                            "label": skill_by_id[skill_id].label,
                            "corpus_posting_count": corpus_skill_counts[skill_id],
                        }
                        for skill_id in sorted(
                            missing_ids,
                            key=lambda value: (-corpus_skill_counts[value], value),
                        )
                    ]
                    unmatched_candidate = [
                        {"skill_id": skill_id, "label": skill_by_id[skill_id].label}
                        for skill_id in candidate_order
                        if skill_id not in job_skill_ids
                    ]
                    yield {
                        "job_id": job_id,
                        "title": row["title"],
                        "company": row["company"],
                        "source_url": row["source_url"],
                        "location": row["location"],
                        "remote_type": row["remote_type"],
                        "employment_type": row["employment_type"],
                        "match_score": round(harmonic_f1, 6),
                        "score_components": {
                            "candidate_skill_precision": round(precision, 6),
                            "job_skill_coverage": round(coverage, 6),
                            "harmonic_f1": round(harmonic_f1, 6),
                            "matched_skill_count": len(matched_ids),
                            "candidate_skill_count": len(candidate_ids),
                            "job_skill_count": len(job_skill_ids),
                        },
                        "matched_skills": matched_skills,
                        "not_found_in_candidate_profile": gap_skills,
                        "requirement_status": "unverified",
                        "candidate_skills_not_in_job": unmatched_candidate,
                        "evidence_basis": (
                            "Lexicon matches over job title and combined "
                            "advertisement text; "
                            "the source does not separate requirements from responsibilities."
                        ),
                    }

        ranked = heapq.nsmallest(top_k, matching_records(), key=_ranking_key)
        if counts["postings_scanned"] != job_rows:
            raise ValueError(
                "job/skill sidecar IDs do not cover every job "
                f"(jobs={job_rows}, joined_rows={counts['postings_scanned']})"
            )
        if unknown_job_skills:
            raise ValueError(
                f"job sidecar has skill IDs missing from taxonomy: {sorted(unknown_job_skills)}"
            )
    finally:
        connection.close()

    for rank, record in enumerate(ranked, start=1):
        record["rank"] = rank
        record["not_found_in_candidate_profile"].sort(
            key=lambda item: (
                -corpus_skill_counts[item["skill_id"]],
                item["skill_id"],
            )
        )
        for missing_skill in record["not_found_in_candidate_profile"]:
            missing_skill["corpus_posting_count"] = corpus_skill_counts[missing_skill["skill_id"]]

    _attach_gap_evidence(ranked, jobs_path, taxonomy)

    return {
        "matching_method": "canonical_skill_overlap_harmonic_f1",
        "score_interpretation": (
            "Harmonic mean of candidate skill precision and job skill coverage. "
            "This is taxonomy overlap, not probability of hiring or overall suitability."
        ),
        "candidate": {
            "input_mode": input_mode,
            "skill_ids": candidate_order,
            "skills": [
                {"skill_id": skill_id, "label": skill_by_id[skill_id].label}
                for skill_id in candidate_order
            ],
        },
        "scan_summary": counts,
        "market_skill_frequencies": {
            skill_id: corpus_skill_counts[skill_id] for skill_id in candidate_order
        },
        "ranked_jobs": ranked,
        "limitations": [
            "The seed taxonomy is finite; exact lexicon matches miss unlisted or "
            "context-dependent skills.",
            "The source combines ad sections, so matched terms are not verified "
            "as required qualifications.",
            "No location, seniority, language, salary, or human relevance labels "
            "are used in ranking.",
            "Market skill counts are historical corpus frequencies, not current "
            "demand or learning recommendations.",
        ],
    }
