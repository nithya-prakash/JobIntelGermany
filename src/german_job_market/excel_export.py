"""Excel workbook of skill demand (`gjmi export-excel`), for readers without Power BI.

Built from the same tables as the Power BI export (`bi_export._create_tables`), so it
has the same rule: derived counts only, no ad text. Sheets:

- Skill demand: postings per skill and their share of all postings, with a bar chart
- By city: skill share per city (cities with at least 200 postings), as a flat table
  ready for a PivotTable
- Skill pairs: skills that appear together in at least 20 postings
- About: what the numbers are and how they were made
"""

from pathlib import Path
from typing import Any

import duckdb
from openpyxl import Workbook
from openpyxl.chart import BarChart, Reference
from openpyxl.styles import Font
from openpyxl.worksheet.table import Table, TableStyleInfo
from openpyxl.worksheet.worksheet import Worksheet

from german_job_market import bi_export

TOP_IN_CHART = 15


def _sheet(
    ws: Worksheet, name: str, header: list[str], rows: list[tuple[Any, ...]], widths: list[int]
) -> None:
    ws.append(header)
    for row in rows:
        ws.append(list(row))
    ws.freeze_panes = "A2"
    for i, width in enumerate(widths):
        ws.column_dimensions[chr(ord("A") + i)].width = width
    if rows:  # an Excel table: filter buttons, banded rows, and a clean PivotTable source
        ref = f"A1:{chr(ord('A') + len(header) - 1)}{len(rows) + 1}"
        table = Table(displayName=name, ref=ref)
        table.tableStyleInfo = TableStyleInfo(name="TableStyleMedium2", showRowStripes=True)
        ws.add_table(table)


def _percent(ws: Worksheet, column: str, rows: int) -> None:
    for cell in ws[column][1 : rows + 1]:
        cell.number_format = "0.0%"


def export(data_dir: Path, out: Path, taxonomy_path: Path) -> dict[str, int]:
    with duckdb.connect() as con:
        bi_export._create_tables(con, data_dir, taxonomy_path)
        total = con.execute("SELECT count(*) FROM fact_job").fetchone()[0]  # type: ignore[index]
        demand = con.execute(
            """
            SELECT d.label, d.category, count(DISTINCT b.job_id) AS postings,
                   count(DISTINCT b.job_id) / ? AS share
            FROM bridge_job_skill b JOIN dim_skill d USING (skill_id)
            GROUP BY d.label, d.category ORDER BY postings DESC, d.label
            """,
            [total],
        ).fetchall()
        by_city = con.execute(
            """
            SELECT a.city, d.label, a.jobs_with_skill, a.city_jobs, a.share_of_city_jobs
            FROM agg_skill_by_city a JOIN dim_skill d USING (skill_id)
            ORDER BY a.city, a.jobs_with_skill DESC, d.label
            """
        ).fetchall()
        pairs = con.execute(
            """
            SELECT da.label, db.label, p.jobs_with_both
            FROM agg_skill_pairs p
            JOIN dim_skill da ON da.skill_id = p.skill_a
            JOIN dim_skill db ON db.skill_id = p.skill_b
            ORDER BY p.jobs_with_both DESC, da.label, db.label
            """
        ).fetchall()

    wb = Workbook()
    ws = wb.active
    ws.title = "Skill demand"
    _sheet(
        ws,
        "SkillDemand",
        ["Skill", "Category", "Postings", "Share of all postings"],
        demand,
        [28, 16, 12, 22],
    )
    _percent(ws, "D", len(demand))
    if demand:
        chart = BarChart()
        chart.type, chart.title, chart.legend = (
            "bar",
            f"Top {TOP_IN_CHART} skills by postings",
            None,
        )
        shown = min(TOP_IN_CHART, len(demand))
        chart.add_data(
            Reference(ws, min_col=3, min_row=1, max_row=shown + 1), titles_from_data=True
        )
        chart.set_categories(Reference(ws, min_col=1, min_row=2, max_row=shown + 1))
        chart.y_axis.title, chart.height, chart.width = "Postings", 10, 18
        chart.x_axis.scaling.orientation = "maxMin"  # biggest at the top
        ws.add_chart(chart, "F2")

    ws = wb.create_sheet("By city")
    header = ["City", "Skill", "Postings with skill", "City postings", "Share of city postings"]
    _sheet(ws, "SkillByCity", header, by_city, [24, 28, 18, 14, 22])
    _percent(ws, "E", len(by_city))

    ws = wb.create_sheet("Skill pairs")
    _sheet(ws, "SkillPairs", ["Skill", "Together with", "Postings with both"], pairs, [28, 28, 18])

    ws = wb.create_sheet("About")
    notes = [
        ("Postings", total),
        ("Source", "StepStone job ads (see the repository README for the dataset and its licence)"),
        ("Skills", "Found by the rule-based extractor in gjmi extract (63-skill taxonomy)"),
        ("Not included", "Ad text, titles and employers: only derived counts leave the pipeline"),
        ("By city", f"Cities with at least {bi_export.MIN_CITY_JOBS} postings"),
        ("Skill pairs", f"Pairs found together in at least {bi_export.MIN_PAIR_JOBS} postings"),
        ("Made with", "gjmi export-excel"),
    ]
    for key, value in notes:
        ws.append([key, value])
        ws.cell(ws.max_row, 1).font = Font(bold=True)
    ws.column_dimensions["A"].width, ws.column_dimensions["B"].width = 14, 90

    out.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out)
    return {
        "postings": int(total),
        "skills": len(demand),
        "city_rows": len(by_city),
        "pairs": len(pairs),
    }
