"""Batch skill extraction over the processed postings, written as a Parquet sidecar."""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pyarrow as pa
import pyarrow.parquet as pq

from german_job_market.skills import SkillTaxonomy, extract_posting_skills

if TYPE_CHECKING:
    from german_job_market.lemmas import LemmaMatcher
    from german_job_market.stems import StemMatcher


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _report_path(path: Path) -> str:
    resolved = path.resolve()
    try:
        return resolved.relative_to(Path.cwd().resolve()).as_posix()
    except ValueError:
        return path.name


def run_extraction(
    input_path: Path,
    output_path: Path,
    taxonomy: SkillTaxonomy,
    report_path: Path,
    batch_size: int = 2048,
    second_pass: LemmaMatcher | StemMatcher | None = None,
) -> dict[str, Any]:
    """Extract skill IDs for every posting and write a compact Parquet sidecar. With
    `second_pass`, the spaCy lemma pass (about 60 ads a second on one core) or the
    NLTK stem pass is added."""
    if batch_size < 1:
        raise ValueError("batch_size must be positive")
    if not input_path.is_file():
        raise FileNotFoundError(input_path)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    parquet_file = pq.ParquetFile(input_path)
    expected = {"job_id", "title", "description"}
    missing_columns = expected.difference(parquet_file.schema_arrow.names)
    if missing_columns:
        raise ValueError(f"input is missing required columns: {sorted(missing_columns)}")

    output_schema = pa.schema(
        [
            pa.field("job_id", pa.string(), nullable=False),
            pa.field("skill_ids", pa.list_(pa.string())),
        ]
    )
    counts: Counter[str] = Counter()
    records = 0
    records_with_skills = 0
    with pq.ParquetWriter(output_path, output_schema, compression="zstd") as writer:
        for batch in parquet_file.iter_batches(
            batch_size=batch_size, columns=["job_id", "title", "description"]
        ):
            values = batch.to_pydict()
            job_ids = values["job_id"]
            titles = values["title"]
            descriptions = values["description"]
            skill_rows = [
                extract_posting_skills(title, description, taxonomy)
                for title, description in zip(titles, descriptions, strict=True)
            ]
            if second_pass is not None:
                texts = (
                    " ".join(v for v in (t, d) if v)
                    for t, d in zip(titles, descriptions, strict=True)
                )
                skill_rows = [
                    second_pass.merge(row, found)
                    for row, found in zip(skill_rows, second_pass.extract_many(texts), strict=True)
                ]
            for skill_row in skill_rows:
                counts.update(skill_row)
                records_with_skills += bool(skill_row)
            writer.write_table(
                pa.Table.from_arrays(
                    [
                        pa.array(job_ids, type=pa.string()),
                        pa.array(skill_rows, type=pa.list_(pa.string())),
                    ],
                    schema=output_schema,
                )
            )
            records += len(job_ids)

    skill_by_id = taxonomy.by_id
    report: dict[str, Any] = {
        "task": "bilingual_rule_based_skill_extraction",
        "generated_at_utc": datetime.now(UTC).isoformat(),
        "taxonomy_version": taxonomy.version,
        "taxonomy_sha256": taxonomy.fingerprint,
        "taxonomy_size": len(taxonomy.skills),
        "lemma_pass": getattr(second_pass, "name", None) == "spacy_lemmas",
        "stem_pass": getattr(second_pass, "name", None) == "nltk_stems",
        "input": _report_path(input_path),
        "input_sha256": file_sha256(input_path),
        "output": _report_path(output_path),
        "output_sha256": file_sha256(output_path),
        "records_processed": records,
        "records_with_skills": records_with_skills,
        "skill_assignments": sum(counts.values()),
        "unique_skills_observed": len(counts),
        "top_skills_by_posting_count": [
            {"skill_id": skill_id, "label": skill_by_id[skill_id].label, "count": count}
            for skill_id, count in counts.most_common(20)
        ],
    }
    report_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return report


def _metrics(gold: set[tuple[str, str]], predicted: set[tuple[str, str]]) -> dict[str, float | int]:
    true_positive = len(gold & predicted)
    false_positive = len(predicted - gold)
    false_negative = len(gold - predicted)
    precision = (
        true_positive / (true_positive + false_positive) if true_positive + false_positive else 0.0
    )
    recall = (
        true_positive / (true_positive + false_negative) if true_positive + false_negative else 0.0
    )
    f1 = (2 * precision * recall / (precision + recall)) if precision + recall else 0.0
    return {
        "true_positive": true_positive,
        "false_positive": false_positive,
        "false_negative": false_negative,
        "gold_count": len(gold),
        "predicted_count": len(predicted),
        "precision": precision,
        "recall": recall,
        "f1": f1,
    }
