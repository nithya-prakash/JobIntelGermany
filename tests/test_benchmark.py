from pathlib import Path

import pytest

from german_job_market.benchmark import (
    _cohen_kappa,
    _load_annotations,
    _read_jsonl,
    graded_metrics,
    score_matching_benchmark,
    score_skill_benchmark,
    validate_match_queries,
)
from german_job_market.skills import load_taxonomy

ROOT = Path(__file__).resolve().parents[1]
TAX = load_taxonomy(ROOT / "configs/skill_taxonomy.toml")


def test_skill_scorer_reports_no_labels(tmp_path: Path) -> None:
    manifest = tmp_path / "m.jsonl"
    manifest.write_text('{"job_id":"a","split":"dev","stratum":"x"}\n')
    out = score_skill_benchmark(
        manifest, tmp_path / "ann", tmp_path / "j.parquet", TAX, tmp_path / "r.json"
    )
    assert out["status"] == "no_labels"
    assert "results" not in out


def test_matching_scorer_refuses_without_labels(tmp_path: Path) -> None:
    out = score_matching_benchmark(
        tmp_path / "q", tmp_path / "s", tmp_path / "p", TAX, tmp_path / "r.json"
    )
    assert out["status"] == "no_labels"


def test_candidate_cannot_cross_splits() -> None:
    qs = [
        {"query_id": "1", "candidate_id": "c", "split": "dev", "candidate_skill_ids": ["python"]},
        {"query_id": "2", "candidate_id": "c", "split": "test", "candidate_skill_ids": ["python"]},
    ]
    with pytest.raises(ValueError, match="both splits"):
        validate_match_queries(qs, TAX)


def test_graded_metrics_and_kappa() -> None:
    m = graded_metrics(["a", "b", "c"], {"a": 0, "b": 2, "c": 1}, 3)
    assert m["mrr"] == 0.5
    assert m["precision_at_k"] == pytest.approx(1 / 3)  # only grade >= 2 counts
    assert 0 < m["ndcg_at_k"] < 1
    same = {"j": {"python"}}
    assert _cohen_kappa(same, same, 63) == 1.0


def test_grade_scale_is_0_to_3(tmp_path: Path) -> None:
    import json

    q = tmp_path / "q.jsonl"
    q.write_text(
        '{"query_id":"1","candidate_id":"c","split":"dev","candidate_skill_ids":["python"]}\n'
    )
    s = tmp_path / "s.jsonl"
    s.write_text(json.dumps({"query_id": "1", "job_id": "a", "grade": 4, "judge": "x"}) + "\n")
    p = tmp_path / "p.json"
    p.write_text('{"1": {"matcher": ["a"], "random": []}}')
    with pytest.raises(ValueError, match="0, 1, 2, 3"):
        score_matching_benchmark(q, s, p, TAX, tmp_path / "r.json")


def test_source_job_leakage_is_rejected(tmp_path: Path) -> None:
    import json

    q = tmp_path / "q.jsonl"
    q.write_text(
        '{"query_id":"1","candidate_id":"c","split":"dev","candidate_skill_ids":["python"],'
        '"source_job_id":"a"}\n'
    )
    s = tmp_path / "s.jsonl"
    s.write_text(json.dumps({"query_id": "1", "job_id": "a", "grade": 1, "judge": "x"}) + "\n")
    p = tmp_path / "p.json"
    p.write_text('{"1": {"matcher": ["a"], "random": []}}')
    with pytest.raises(ValueError, match="leakage"):
        score_matching_benchmark(q, s, p, TAX, tmp_path / "r.json")


def test_committed_matching_benchmark_reproduces_the_readme(tmp_path: Path) -> None:
    ev = ROOT / "data/evaluation/matching"
    out = score_matching_benchmark(
        ev / "queries.jsonl",
        ev / "pool_sheet.jsonl",
        ev / "pool_provenance.json",
        TAX,
        tmp_path / "r.json",
    )
    assert out["status"] == "scored" and out["queries_fully_judged"] == 30
    mean = {
        s: {m: round(v["mean"], 3) for m, v in out["systems"][s].items()} for s in out["systems"]
    }
    assert (mean["matcher"]["precision_at_k"], mean["matcher"]["mrr"]) == (0.853, 0.95)
    assert (mean["random"]["precision_at_k"], mean["random"]["mrr"]) == (0.143, 0.308)


def test_annotator_agreement_matches_the_readme() -> None:
    ev = ROOT / "data/evaluation/skill_v2"
    ids = {m["job_id"] for m in _read_jsonl(ev / "manifest.jsonl")}
    human = _load_annotations(ev / "annotations/nithya.jsonl", ids, TAX)
    llm = _load_annotations(ev / "annotations/llm.jsonl", ids, TAX)
    kappa = _cohen_kappa(llm, human, len(TAX.by_id))
    assert kappa is not None and round(kappa, 2) == 0.51
