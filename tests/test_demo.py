import socket
import threading
import urllib.request
from pathlib import Path

from german_job_market.demo import make_server, render_page
from german_job_market.skills import load_taxonomy


def test_render_page_escapes_and_lists_skills() -> None:
    taxonomy = load_taxonomy(Path("configs/skill_taxonomy.toml"))
    page = render_page(taxonomy, None, "<script>x</script>")
    assert "&lt;script&gt;" in page and "<script>" not in page
    assert page.count('name="skill"') == len(taxonomy.skills)


def test_idle_connection_does_not_block_the_page() -> None:
    # Browsers open spare connections ahead of time; a single-threaded server waits on them forever.
    taxonomy = load_taxonomy(Path("configs/skill_taxonomy.toml"))
    server = make_server(taxonomy, Path("missing.parquet"), Path("missing.parquet"), 0, 10)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    port = server.server_address[1]
    try:
        with socket.create_connection(("127.0.0.1", port)):
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=5) as response:
                assert response.status == 200
    finally:
        server.shutdown()
        server.server_close()
