"""Discover a Flask app in the current project and smoke-test it over HTTP."""

from contextlib import contextmanager
from unittest.mock import patch
import argparse
import importlib
import os
from pathlib import Path
import sys
import tempfile
from threading import Thread
import traceback

from .runner import main
from .discovery import FixtureBuilder, discover_checks, isolate_database_environment, isolated_db


class AppImportFailure(Exception):
    def __init__(self, candidate, cause):
        self.candidate = candidate
        self.cause = cause
        super().__init__(str(cause))


class AppNotFound(Exception):
    pass


def _redact(text):
    for key, value in os.environ.items():
        if value and len(value) >= 8 and any(word in key.upper() for word in ("SECRET", "TOKEN", "KEY", "PASSWORD")):
            text = text.replace(value, "[redacted]")
    return text


def report_app_error(project, error):
    if isinstance(error, AppImportFailure):
        cause = error.cause
        if isinstance(cause, SyntaxError) and cause.filename:
            location = f"{cause.filename}:{cause.lineno}"
            if cause.offset:
                location += f":{cause.offset}"
        else:
            frames = traceback.extract_tb(cause.__traceback__)
            project_frames = [frame for frame in frames if Path(frame.filename).is_relative_to(project)]
            frame = project_frames[-1] if project_frames else (frames[-1] if frames else None)
            location = f"{frame.filename}:{frame.lineno}" if frame else "unknown"
        print(f"smoke-test: Flask app failed to load from {project}", file=sys.stderr)
        print(f"Entry point: {error.candidate}", file=sys.stderr)
        print(f"Location: {location}", file=sys.stderr)
        print(f"Cause: {_redact(type(cause).__name__ + ': ' + str(cause))}", file=sys.stderr)
        print("Traceback:", file=sys.stderr)
        details = "".join(traceback.format_exception(type(cause), cause, cause.__traceback__))
        print(_redact(details).rstrip(), file=sys.stderr)
        print("The server was not started because the app could not be imported.", file=sys.stderr)
    else:
        print(f"smoke-test: No Flask app found in {project}", file=sys.stderr)
        print(str(error), file=sys.stderr)
        print("Run from the directory containing the runnable Flask app, or pass --app module:app.", file=sys.stderr)


def load_env(project):
    env_path = project / ".env"
    if not env_path.is_file():
        return
    try:
        from dotenv import load_dotenv
    except ImportError:
        # Basic KEY=VALUE files work without python-dotenv.
        for line in env_path.read_text().splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip().removeprefix("export ").strip()
            value = value.strip().strip("\"'")
            if key.isidentifier():
                os.environ.setdefault(key, value)
    else:
        load_dotenv(env_path, override=False)


def find_app(spec):
    candidates = [spec] if spec else ["wsgi:app", "app:app", "app:create_app", "run:app", "run:create_app", "main:app", "main:create_app"]
    missing = []
    for candidate in candidates:
        if ":" not in candidate:
            raise AppNotFound("--app must look like module:app or module:create_app")
        module_name, attribute = candidate.split(":", 1)
        try:
            module = importlib.import_module(module_name)
        except ModuleNotFoundError as error:
            if error.name == module_name:
                missing.append(candidate)
                continue
            raise AppImportFailure(candidate, error) from error
        except Exception as error:
            raise AppImportFailure(candidate, error) from error
        try:
            obj = getattr(module, attribute)
        except AttributeError:
            missing.append(candidate)
            continue
        try:
            app = obj() if attribute == "create_app" and callable(obj) else obj
            if hasattr(app, "url_map") and hasattr(app, "wsgi_app"):
                return app
            raise TypeError(f"{candidate} did not return a Flask app")
        except Exception as error:
            raise AppImportFailure(candidate, error) from error
    raise AppNotFound("Tried: " + ", ".join(missing))


def auth_headers():
    for name in ("SMOKE_TOKEN", "API_TOKEN", "ACCESS_TOKEN", "BEARER_TOKEN"):
        token = os.environ.get(name)
        if token:
            return {"Authorization": f"Bearer {token}"}
    return None


@contextmanager
def temporary_sqlite(directory, enabled):
    """Redirect a single Flask-SQLAlchemy SQLite engine before it opens."""
    if enabled:
        try:
            from flask_sqlalchemy import SQLAlchemy
        except ImportError:
            pass
        else:
            initialize = SQLAlchemy.init_app

            def initialize_test_database(extension, app):
                uri = str(app.config.get("SQLALCHEMY_DATABASE_URI", ""))
                if uri.startswith("sqlite:") and not app.config.get("SQLALCHEMY_BINDS"):
                    app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///" + str(directory / "smoke.sqlite")
                return initialize(extension, app)

            with patch.object(SQLAlchemy, "init_app", initialize_test_database):
                yield
            return
    yield


def cli():
    parser = argparse.ArgumentParser(description="Smoke-test a Flask API from its project root")
    parser.add_argument("--app", help="Flask import path, e.g. wsgi:app")
    parser.add_argument("--url", help="existing server URL; otherwise start a temporary local server")
    parser.add_argument("--all", action="store_true", help="print results without opening the TUI")
    parser.add_argument("--writes", action="store_true", help="allow writes to this disposable local app even without database isolation")
    args = parser.parse_args()
    if args.writes and args.url:
        parser.error("--writes is for local apps started by smoke-test")
    project = Path.cwd()
    sys.path.insert(0, str(project))
    load_env(project)
    with tempfile.TemporaryDirectory(prefix="smoke-test-db-") as directory:
        if not args.url:
            isolate_database_environment(Path(directory))
        try:
            with temporary_sqlite(Path(directory), enabled=not args.url):
                app = find_app(args.app)
        except (AppImportFailure, AppNotFound) as error:
            report_app_error(project, error)
            return 2
        database = isolated_db(app, Path(directory)) if not args.url else None
        if database is not None:
            with app.app_context():
                engines = database.engines
                url = engines[None].url
                isolated = (set(engines) == {None} and url.get_backend_name() == "sqlite"
                            and url.database and Path(url.database).resolve().is_relative_to(Path(directory).resolve()))
                if not isolated:
                    database = None
        allow_writes = database is not None or args.writes
        checks = discover_checks(app, allow_writes=allow_writes, read_headers=auth_headers())
        before_each = FixtureBuilder(app, database) if allow_writes else None
        scheduled = {check.name for check in checks}
        skipped = sorted(f"{method} {rule.rule}" for rule in app.url_map.iter_rules()
                         if rule.endpoint != "static" for method in rule.methods
                         if method in {"GET", "POST", "PUT", "PATCH", "DELETE"}
                         and f"{method} {rule.rule}" not in scheduled)
        notice = "Write checks enabled on your disposable local app." if args.writes and database is None else None
        if skipped:
            notice = f"Read-only run: skipped {len(skipped)} routes (no isolated database)."
            print(*skipped, sep="\n", file=sys.stderr)
        if not checks:
            parser.error("no smoke checks were found")
        if args.url:
            return main(args.url, checks, ["--all"] if args.all else [], before_each=before_each, notice=notice)

        from werkzeug.serving import make_server
        import logging

        logging.getLogger("werkzeug").setLevel(logging.ERROR)
        server = make_server("127.0.0.1", 0, app)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            url = f"http://127.0.0.1:{server.server_port}"
            if before_each:
                before_each.base_url = url
            return main(url, checks, ["--all"] if args.all else [], before_each=before_each, notice=notice)
        finally:
            server.shutdown()
            thread.join(timeout=2)


if __name__ == "__main__":
    raise SystemExit(cli())
