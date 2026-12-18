from pathlib import Path

import duckdb
import pytest
from openpyxl import load_workbook

from german_job_market import bi_export, excel_export

TAXONOMY = Path(__file__).resolve().parents[1] / "configs" / "skill_taxonomy.toml"


def _write_inputs(data_dir: Path) -> None:
    """Same three postings as tests/test_bi_export.py: two in Berlin, one whose
    location is a scraper banner."""
    con = duckdb.connect()
    con.execute(
        """COPY (SELECT * FROM (VALUES
            ('a', 'Berlin', '2023-04-04'),
            ('b', 'Berlin', '2023-04-04'),
            ('c', 'Sei einer der ersten Bewerber', '2023-04-04')
        ) t(job_id, location, collection_date))
        TO ? (FORMAT parquet)""",
        [str(data_dir / "jobs.parquet")],
    )
    con.execute(
        """COPY (SELECT * FROM (VALUES
            ('a', ['python', 'sql']),
            ('b', CAST([] AS VARCHAR[])),
            ('c', ['python'])
        ) t(job_id, skill_ids))
        TO ? (FORMAT parquet)""",
        [str(data_dir / "job_skills.parquet")],
    )


@pytest.fixture
def workbook(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(bi_export, "MIN_CITY_JOBS", 2)
    monkeypatch.setattr(bi_export, "MIN_PAIR_JOBS", 1)
    _write_inputs(tmp_path)
    counts = excel_export.export(tmp_path, tmp_path / "out.xlsx", TAXONOMY)
    assert counts == {"postings": 3, "skills": 2, "city_rows": 2, "pairs": 1}
    return load_workbook(tmp_path / "out.xlsx")


def test_sheets(workbook):
    assert workbook.sheetnames == ["Skill demand", "By city", "Skill pairs", "About"]


def test_skill_demand_counts_postings_and_shares(workbook):
    rows = list(workbook["Skill demand"].iter_rows(values_only=True))
    assert rows[0] == ("Skill", "Category", "Postings", "Share of all postings")
    python = next(r for r in rows if r[0] == "Python")
    assert python[2] == 2 and python[3] == pytest.approx(2 / 3)
    assert workbook["Skill demand"]["D2"].number_format == "0.0%"
    assert workbook["Skill demand"]._charts  # the bar chart


def test_scraper_banner_is_not_a_city(workbook):
    cities = {r[0] for r in workbook["By city"].iter_rows(min_row=2, values_only=True)}
    assert cities == {"Berlin"}


def test_no_ad_text_is_exported(workbook):
    for ws in workbook:
        for row in ws.iter_rows(values_only=True):
            assert not any(isinstance(v, str) and len(v) > 120 for v in row)
