"""Shared pytest fixtures: a local test site and a real headless browser.

pytest finds this file automatically; any test can ask for these fixtures by parameter name.
"""

import os
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
from playwright.sync_api import sync_playwright

SITE_DIR = Path(__file__).parent / "fixtures" / "site"

# A2 (D138): the CTA matrix clicks the start page's links at three scroll positions and two
# widths after every crawl; most tests crawl small pages for other reasons, so it's off here
# and on in the tests about it (Settings(cta_matrix=True), or cta_matrix() itself).
os.environ.setdefault("CTA_MATRIX", "false")
# A3 (D146): the idle watch keeps the start page open for 40 s after every crawl; off here too,
# on in the tests about it.
os.environ.setdefault("IDLE_WATCH_SECONDS", "0")


RECEIVED_POSTS: list[str] = []  # paths of the POSTs /sink/ received, in order


@pytest.fixture
def received_posts():
    """The POSTs the test site received during this test (A5)."""
    RECEIVED_POSTS.clear()
    return RECEIVED_POSTS


class QuietHandler(SimpleHTTPRequestHandler):
    """Serves the test site's files, plus two test endpoints, without logging each request.

    /status/<code>  → an empty response with that HTTP status (e.g. /status/500)
    /redirect?to=X  → a 302 redirect to X
    /spa/...        → A7: a missing file gets the app's page (200, text/html, no Cache-Control)
    /spa-ok/        → its page with Cache-Control: no-cache; a missing file is a 404
    /gen/<name>     → A3: generated JSON (rates: large, with internal fields; health; updates)
    """

    def do_GET(self):
        parts = urlsplit(self.path)
        if parts.path.startswith("/spa/") and not (SITE_DIR / parts.path[1:]).is_file():
            self._send_page(SITE_DIR / "spa" / "index.html", cache_control=None)
            return
        if parts.path.startswith("/gen/"):
            self._send_json(parts.path.removeprefix("/gen/"))
            return
        if parts.path == "/spa-ok/":
            self._send_page(SITE_DIR / "spa-ok" / "index.html", cache_control="no-cache")
            return
        if parts.path.startswith("/status/"):
            self.send_response(int(parts.path.rsplit("/", 1)[1]))
            self.end_headers()
            return
        if parts.path == "/redirect":
            self.send_response(302)
            self.send_header("Location", parse_qs(parts.query)["to"][0])
            self.end_headers()
            return
        super().do_GET()

    def _send_json(self, name: str) -> None:
        """A3: /gen/rates (about 120 KB, internal fields), /gen/health (tiny), /gen/updates."""
        import json

        if name == "rates":
            rows = [
                {"pair": f"P{i}", "history": [i + t / 1000 for t in range(400)],
                 "internal_margin": 0.01, "commissionOverride": 0.002, "shipping_cost": 4.5}
                for i in range(40)
            ]  # fmt: skip
            data = {"rates": rows}
        elif name == "health":
            data = {"ok": True}
        else:
            data = {"unread": 2}
        body = json.dumps(data).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_page(self, path: Path, cache_control: str | None) -> None:
        body = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        if cache_control:
            self.send_header("Cache-Control", cache_control)
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        """/sink/<name> takes any POST and remembers it (A5: did a send reach the site?);
        everything else answers 501, as a static file server does."""
        parts = urlsplit(self.path)
        if not parts.path.startswith("/sink/"):
            self.send_error(501)
            return
        length = int(self.headers.get("Content-Length") or 0)
        self.rfile.read(length)
        RECEIVED_POSTS.append(parts.path)
        self.send_response(204)
        self.end_headers()

    def log_message(self, format, *args):
        pass


@pytest.fixture(scope="session")
def site_url():
    """Serve tests/fixtures/site over real HTTP for the whole test session.

    Port 0 asks the OS for any free port, so tests never clash with something already running.
    The server runs in a background thread because serve_forever() blocks.
    """
    server = ThreadingHTTPServer(("127.0.0.1", 0), partial(QuietHandler, directory=SITE_DIR))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()


@pytest.fixture(scope="session")
def browser():
    """One headless Chromium for all tests: launching it takes about a second."""
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        yield browser
        browser.close()


@pytest.fixture
def context(browser):
    """A fresh browser context (like a new incognito window) per test, so no state leaks."""
    context = browser.new_context()
    yield context
    context.close()


# --- Database fixtures -------------------------------------------------------------------------

MIGRATIONS_DIR = Path(__file__).resolve().parents[3] / "apps" / "web" / "prisma" / "migrations"
TEST_DB = "agent_test"


def apply_migrations(engine) -> None:
    """Run Prisma's migration SQL files in order: the real schema, without needing Node."""
    with engine.begin() as conn:
        for sql_file in sorted(MIGRATIONS_DIR.glob("*/migration.sql")):
            conn.exec_driver_sql(sql_file.read_text().replace("%", "%%"))  # % is a placeholder


@pytest.fixture(scope="session")
def db_engine():
    """A fresh `agent_test` database with the current schema, for the whole session.

    Skips DB tests when Postgres isn't running (`npm run db:up`), unless REQUIRE_DB=1 (CI),
    where a missing database is a failure.
    """
    from sqlalchemy import create_engine, text
    from sqlalchemy.engine import make_url
    from sqlalchemy.exc import OperationalError

    from worker.config import Settings

    admin_url = Settings().admin_sqlalchemy_url()
    try:
        admin = create_engine(admin_url, isolation_level="AUTOCOMMIT")
        with admin.connect() as conn:
            conn.execute(text(f"DROP DATABASE IF EXISTS {TEST_DB} WITH (FORCE)"))
            conn.execute(text(f"CREATE DATABASE {TEST_DB}"))
        admin.dispose()
    except OperationalError as error:
        if os.environ.get("REQUIRE_DB") == "1":
            raise
        pytest.skip(f"Postgres not reachable ({error.__class__.__name__}); run `npm run db:up`")

    engine = create_engine(make_url(admin_url).set(database=TEST_DB))
    apply_migrations(engine)
    yield engine
    engine.dispose()


@pytest.fixture
def sessions(db_engine):
    """A session factory on an emptied test database."""
    from sqlalchemy import text

    from worker.db.models import Base
    from worker.db.session import make_session_factory

    # plans is reference data seeded by its migration (run 5, K4): kept between tests.
    tables = ", ".join(t.name for t in Base.metadata.sorted_tables if t.name != "plans")
    with db_engine.begin() as conn:
        conn.execute(text(f"TRUNCATE {tables} CASCADE"))
    return make_session_factory(db_engine)


@pytest.fixture
def workspace(sessions):
    from worker.db.models import Workspace

    with sessions() as session:
        ws = Workspace(name="Test workspace", slug="test")
        session.add(ws)
        session.commit()
        return ws


@pytest.fixture(scope="session")
def worker_engine(db_engine):
    """The test database as ata_worker, the role production's worker uses (run 5, K3): not a
    superuser, no row-level-security bypass. Dev-only password."""
    from sqlalchemy import create_engine, text

    password = os.environ.get("DB_WORKER_PASSWORD", "ata_worker_dev")
    with db_engine.begin() as conn:
        conn.execute(text(f"ALTER ROLE ata_worker WITH LOGIN PASSWORD '{password}'"))
    url = db_engine.url.set(username="ata_worker", password=password)
    engine = create_engine(url)
    yield engine
    engine.dispose()


@pytest.fixture
def worker_sessions(sessions, worker_engine):
    """Sessions as ata_worker on the emptied test database (fixtures still use `sessions`)."""
    from worker.db.session import make_session_factory

    return make_session_factory(worker_engine)
