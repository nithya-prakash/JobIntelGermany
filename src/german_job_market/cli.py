"""One command line for the whole pipeline: `gjmi <command>`, with paths from the project layout."""

from __future__ import annotations

import argparse
import json
import logging
import os
import tomllib
from pathlib import Path
from typing import TYPE_CHECKING, Any

from german_job_market import benchmark, bi_export, demo, excel_export
from german_job_market.ingestion import ingest_archive
from german_job_market.matching import rank_jobs
from german_job_market.quality import build_report
from german_job_market.skill_pipeline import run_extraction
from german_job_market.skills import SkillTaxonomy, extract_skill_ids, load_taxonomy

if TYPE_CHECKING:
    from german_job_market.lemmas import LemmaMatcher
    from german_job_market.stems import StemMatcher


def _project_root() -> Path:
    """Relative, so reports never record a local absolute path."""
    for candidate in (Path.cwd(), *Path.cwd().parents):
        if (candidate / "configs/source.toml").is_file():
            return Path(os.path.relpath(candidate))
    return Path(".")


ROOT = _project_root()
PROCESSED = ROOT / "data/processed"
EVAL = ROOT / "data/evaluation"


def _read_profile(path: Path) -> list[str]:
    profile: Any = json.loads(path.read_text(encoding="utf-8"))
    skill_ids = profile.get("skill_ids") if isinstance(profile, dict) else None
    if not isinstance(skill_ids, list) or not all(isinstance(item, str) for item in skill_ids):
        raise ValueError("candidate profile must be a JSON object with a string array skill_ids")
    return skill_ids


def _ingest(args: argparse.Namespace) -> dict[str, Any]:
    with (ROOT / "configs/source.toml").open("rb") as source_file:
        metadata = tomllib.load(source_file)
    stats = ingest_archive(args.archive, args.jobs, batch_size=1024)
    report = build_report(
        archive=args.archive,
        parquet_path=args.jobs,
        duckdb_path=PROCESSED / "jobs.duckdb",
        stats=stats,
        source_metadata=metadata,
    )
    path = ROOT / "reports/ingestion_quality.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report


def _match(args: argparse.Namespace) -> dict[str, Any]:
    taxonomy = load_taxonomy(args.taxonomy)
    if args.profile is not None:
        skill_ids, mode = _read_profile(args.profile), "structured_skill_ids"
    else:  # CV text stays in memory and is never written anywhere
        skill_ids = extract_skill_ids(args.cv.read_text(encoding="utf-8"), taxonomy)
        mode = "local_cv_lexicon_extraction"
    return rank_jobs(skill_ids, args.jobs, args.skills, taxonomy, top_k=args.top_k, input_mode=mode)


def _second_pass(
    args: argparse.Namespace, taxonomy: SkillTaxonomy
) -> LemmaMatcher | StemMatcher | None:
    if args.lemmas:
        from german_job_market.lemmas import LemmaMatcher

        return LemmaMatcher(taxonomy)
    if args.stems:
        from german_job_market.stems import StemMatcher

        return StemMatcher(taxonomy)
    return None


def _add_second_pass_flags(command: argparse.ArgumentParser) -> None:
    passes = command.add_mutually_exclusive_group()
    passes.add_argument("--lemmas", action="store_true", help="add the spaCy lemma pass")
    passes.add_argument("--stems", action="store_true", help="add the NLTK stem pass")


def main() -> None:
    parser = argparse.ArgumentParser(prog="gjmi", description=__doc__)
    parser.add_argument("--jobs", type=Path, default=PROCESSED / "jobs.parquet")
    parser.add_argument("--skills", type=Path, default=PROCESSED / "job_skills.parquet")
    parser.add_argument("--taxonomy", type=Path, default=ROOT / "configs/skill_taxonomy.toml")
    commands = parser.add_subparsers(dest="command", required=True)
    ingest = commands.add_parser("ingest", help="archive -> redacted, deduplicated Parquet")
    ingest.add_argument("--archive", type=Path, default=ROOT / "data/raw/stepstone-v2.zip")
    extract = commands.add_parser("extract", help="skill sidecar for every posting")
    _add_second_pass_flags(extract)
    match = commands.add_parser("match", help="rank postings for a skill profile or a CV")
    source = match.add_mutually_exclusive_group(required=True)
    source.add_argument("--profile", type=Path, help='JSON like {"skill_ids": ["python"]}')
    source.add_argument("--cv", type=Path, help="UTF-8 CV text, processed in memory")
    match.add_argument("--top-k", type=int, default=10)
    score_skills = commands.add_parser("score-skills", help="extractor vs adjudicated labels")
    _add_second_pass_flags(score_skills)
    commands.add_parser("score-matching", help="matcher vs random on graded judgements")
    commands.add_parser("export-bi", help="star schema for Power BI (derived fields only)")
    commands.add_parser("export-excel", help="skill-demand workbook (derived fields only)")
    serve = commands.add_parser("demo", help="local web demo on 127.0.0.1")
    serve.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    if args.command == "demo":
        demo.serve(load_taxonomy(args.taxonomy), args.jobs, args.skills, args.port, top_k=10)
        return
    result: Any
    if args.command == "ingest":
        result = _ingest(args)
    elif args.command == "extract":
        taxonomy = load_taxonomy(args.taxonomy)
        result = run_extraction(
            args.jobs,
            args.skills,
            taxonomy,
            ROOT / "reports/skill_extraction.json",
            second_pass=_second_pass(args, taxonomy),
        )
    elif args.command == "match":
        result = _match(args)
    elif args.command == "score-skills":
        taxonomy = load_taxonomy(args.taxonomy)
        suffix = "_lemmas" if args.lemmas else "_stems" if args.stems else ""
        name = f"skill_benchmark{suffix}.json"
        result = benchmark.score_skill_benchmark(
            EVAL / "skill_v2/manifest.jsonl",
            EVAL / "skill_v2/annotations",
            args.jobs,
            taxonomy,
            ROOT / "reports" / name,
            second_pass=_second_pass(args, taxonomy),
        )
    elif args.command == "score-matching":
        taxonomy, report = load_taxonomy(args.taxonomy), ROOT / "reports/matching_benchmark.json"
        result = benchmark.score_matching_benchmark(
            EVAL / "matching/queries.jsonl",
            EVAL / "matching/pool_sheet.jsonl",
            EVAL / "matching/pool_provenance.json",
            taxonomy,
            report,
        )
        if args.jobs.is_file() and args.skills.is_file():  # today's matcher, needs the data
            result["current_matcher"] = benchmark.score_current_matcher(
                EVAL / "matching/queries.jsonl",
                EVAL / "matching/pool_sheet.jsonl",
                args.jobs,
                args.skills,
                taxonomy,
            )
            report.write_text(
                json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
            )
    elif args.command == "export-excel":
        workbook = PROCESSED / "skill_demand.xlsx"
        result = excel_export.export(args.jobs.parent, workbook, args.taxonomy)
    else:
        result = bi_export.export(args.jobs.parent, PROCESSED / "bi", args.taxonomy)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
