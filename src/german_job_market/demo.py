"""Local, single-user web demo for the skills-only matcher (stdlib only, localhost only)."""

from __future__ import annotations

import html
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs

from german_job_market.matching import rank_jobs
from german_job_market.skills import SkillTaxonomy, extract_skill_ids

NOTICE = (
    "Skill-overlap demo on a historical 2023 Stepstone snapshot. The score is taxonomy overlap, "
    "not suitability or hiring probability. 'Not found' skills are not verified requirements. "
    "Text you paste is processed in memory and never stored."
)


CSS = """
* { box-sizing: border-box; }
body { margin: 0; font: 14px/1.5 -apple-system, "Segoe UI", Roboto, sans-serif;
       color: #111827; background: #f9fafb; }
header { display: flex; gap: 14px; align-items: baseline; padding: 14px 32px;
         background: #0f172a; color: #fff; }
header h1 { margin: 0; font-size: 18px; }
header span { color: #94a3b8; font-size: 13px; }
main { max-width: 1060px; margin: 0 auto; padding: 22px 32px; }
.note { margin: 0 0 16px; color: #6b7280; }
.box { margin-bottom: 18px; padding: 16px 20px; border: 1px solid #e5e7eb;
       border-radius: 10px; background: #fff; }
h2 { margin: 0 0 10px; font-size: 12px; font-weight: 600; letter-spacing: .05em;
     text-transform: uppercase; color: #6b7280; }
.skills { display: flex; flex-wrap: wrap; gap: 6px; }
.skills label { padding: 3px 11px; border: 1px solid #d1d5db; border-radius: 99px;
                cursor: pointer; user-select: none; }
.skills input { position: absolute; opacity: 0; }
.skills label:has(input:checked) { border-color: #1d4ed8; background: #1d4ed8; color: #fff; }
.skills label:has(input:focus-visible) { outline: 2px solid #93c5fd; }
textarea { width: 100%; height: 84px; padding: 8px 10px; border: 1px solid #d1d5db;
           border-radius: 6px; font: inherit; }
button { margin-top: 12px; padding: 8px 22px; border: 0; border-radius: 6px;
         background: #1d4ed8; color: #fff; font: inherit; font-weight: 600; cursor: pointer; }
table { width: 100%; border-collapse: collapse; }
th { padding: 6px 8px; border-bottom: 1px solid #e5e7eb; text-align: left; font-size: 11px;
     letter-spacing: .05em; text-transform: uppercase; color: #6b7280; }
td { padding: 10px 8px; border-bottom: 1px solid #f1f5f9; vertical-align: top; }
.job small { display: block; color: #6b7280; }
.bar { width: 70px; height: 5px; margin-top: 4px; border-radius: 3px; background: #e5e7eb; }
.bar i { display: block; height: 5px; border-radius: 3px; background: #16a34a; }
.chip { display: inline-block; margin: 0 4px 4px 0; padding: 0 8px; border-radius: 99px;
        font-size: 12px; }
.have { background: #dcfce7; color: #166534; }
.gap { background: #f3f4f6; color: #4b5563; }
.err { color: #b91c1c; }
"""


def _chips(labels: list[str], kind: str) -> str:
    return "".join(f'<span class="chip {kind}">{html.escape(x)}</span>' for x in labels)


def _job_row(job: dict[str, Any]) -> str:
    matched = [m["label"] for m in job["matched_skills"]]
    gaps = [g.get("label", "") for g in job.get("not_found_in_candidate_profile") or []]
    where = f"{job['company'] or ''} · {job['location'] or ''}"
    score = job["match_score"]
    return (
        f'<tr><td class="job"><b>{html.escape(str(job["title"]))}</b>'
        f"<small>{html.escape(where)}</small></td>"
        f'<td><b>{score:.2f}</b><div class="bar"><i style="width:{score:.0%}"></i></div></td>'
        f"<td>{_chips(matched, 'have')}</td><td>{_chips(gaps, 'gap')}</td></tr>"
    )


def render_page(taxonomy: SkillTaxonomy, result: dict[str, Any] | None, error: str | None) -> str:
    """Render the form and optional results as one HTML page.

    Skills used for the last match stay ticked, including those found in pasted text;
    the pasted text itself is not sent back.
    """
    used = {s["skill_id"] for s in result["candidate"]["skills"]} if result else set()
    boxes = "".join(
        f'<label><input type="checkbox" name="skill" value="{html.escape(s.id)}"'
        f"{' checked' if s.id in used else ''}>{html.escape(s.label)}</label>"
        for s in taxonomy.skills
    )
    body = f'<p class="err">{html.escape(error)}</p>' if error else ""
    if result:
        cand = ", ".join(s["label"] for s in result["candidate"]["skills"])
        rows = "".join(_job_row(job) for job in result["ranked_jobs"])
        body += (
            f'<div class="box"><h2>Top matches for: {html.escape(cand)}</h2><table><tr>'
            "<th>Job</th><th>Score</th><th>Your skills it asks for</th>"
            f"<th>Ad skills not in your profile</th></tr>{rows}</table></div>"
        )
    return f"""<!doctype html><meta charset="utf-8"><title>German job market matcher</title>
<style>{CSS}</style>
<header><h1>German job market matcher</h1>
<span>skill overlap with 2023 Stepstone job ads</span></header>
<main><p class="note">{html.escape(NOTICE)}</p>
<form method="post" class="box"><h2>Tick your skills</h2><div class="skills">{boxes}</div>
<h2 style="margin-top:16px">or paste CV / skills text (English or German)</h2>
<textarea name="text"></textarea><button>Match</button></form>{body}</main>"""


def make_handler(
    taxonomy: SkillTaxonomy, jobs: Path, skills: Path, top_k: int
) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def _send(self, page: str) -> None:
            data = page.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:
            self._send(render_page(taxonomy, None, None))

        def do_POST(self) -> None:
            length = min(int(self.headers.get("Content-Length", 0)), 200_000)
            form = parse_qs(self.rfile.read(length).decode())
            ids = set(form.get("skill", []))
            ids.update(extract_skill_ids(" ".join(form.get("text", [])), taxonomy))
            ids &= set(taxonomy.by_id)
            try:
                result = rank_jobs(sorted(ids), jobs, skills, taxonomy, top_k=top_k)
                self._send(render_page(taxonomy, result, None))
            except (ValueError, FileNotFoundError) as exc:
                self._send(render_page(taxonomy, None, str(exc)))

        def log_message(self, *args: object) -> None:
            return

    return Handler


def make_server(
    taxonomy: SkillTaxonomy, jobs: Path, skills: Path, port: int, top_k: int
) -> ThreadingHTTPServer:
    """One thread per connection, so a browser's idle spare connection cannot block the page."""
    return ThreadingHTTPServer(("127.0.0.1", port), make_handler(taxonomy, jobs, skills, top_k))


def serve(taxonomy: SkillTaxonomy, jobs: Path, skills: Path, port: int, top_k: int) -> None:
    """Serve the demo on 127.0.0.1 only until interrupted."""
    server = make_server(taxonomy, jobs, skills, port, top_k)
    print(json.dumps({"url": f"http://127.0.0.1:{port}"}), flush=True)
    server.serve_forever()
