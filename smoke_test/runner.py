"""Small curl smoke runner with a terminal interface."""

from dataclasses import dataclass, replace
import json
import os
import subprocess
import tempfile
from pathlib import Path
from urllib.parse import urljoin


@dataclass(frozen=True)
class Check:
    name: str
    method: str
    path: str
    expect: int | tuple[int, ...]
    json_body: object = None
    headers: dict[str, str] | None = None
    contains: str | None = None


@dataclass
class Result:
    check: Check
    status: int | None
    passed: bool
    detail: str
    body: str


def flask_get_checks(app, exclude=(), headers=None):
    """Discover GET routes without path parameters; no requests are sent here."""
    checks = []
    for rule in sorted(app.url_map.iter_rules(), key=lambda item: item.rule):
        if rule.arguments or rule.rule.startswith("/static") or rule.rule in exclude:
            continue
        if "GET" in rule.methods:
            # A protected endpoint returning 401/403 is reachable and has an auth gate.
            checks.append(Check(f"GET {rule.rule}", "GET", rule.rule, (200, 401, 403), headers=headers))
    return checks


def run_check(base_url, check, timeout=5, redact=True):
    url = urljoin(base_url.rstrip("/") + "/", check.path.lstrip("/"))
    with tempfile.TemporaryDirectory(prefix="smoke-tui-") as directory:
        body_path = Path(directory) / "response"
        command = [
            "curl", "--silent", "--show-error", "--max-time", str(timeout),
            "--request", check.method.upper(), "--output", str(body_path),
            "--write-out", "%{http_code}",
        ]
        for key, value in (check.headers or {}).items():
            command.extend(["--header", f"{key}: {value}"])
        if check.json_body is not None:
            command.extend(["--header", "Content-Type: application/json"])
            command.extend(["--data", json.dumps(check.json_body)])
        command.append(url)
        try:
            completed = subprocess.run(command, capture_output=True, text=True, timeout=timeout + 2)
        except FileNotFoundError:
            return Result(check, None, False, "curl is not installed", "")
        except subprocess.TimeoutExpired:
            return Result(check, None, False, f"Timed out after {timeout}s", "")
        body = body_path.read_text(errors="replace") if body_path.exists() else ""
    if redact:
        try:
            parsed = json.loads(body)
            if isinstance(parsed, dict):
                for key in parsed:
                    if any(word in key.lower() for word in ("token", "secret", "password", "api_key")):
                        parsed[key] = "[redacted]"
                body = json.dumps(parsed)
        except (ValueError, TypeError):
            pass
        # Responses can echo credentials; keep loaded secrets out of the display.
        for key, value in os.environ.items():
            if value and len(value) >= 8 and any(word in key.upper() for word in ("SECRET", "TOKEN", "KEY", "PASSWORD")):
                body = body.replace(value, "[redacted]")
    status = int(completed.stdout) if completed.stdout.isdigit() else None
    if completed.returncode:
        detail = completed.stderr.strip() or f"curl exited {completed.returncode}"
        for key, value in os.environ.items():
            if value and len(value) >= 8 and any(word in key.upper() for word in ("SECRET", "TOKEN", "KEY", "PASSWORD")):
                detail = detail.replace(value, "[redacted]")
        return Result(check, status, False, detail, body)
    expected = (check.expect,) if isinstance(check.expect, int) else check.expect
    if status not in expected:
        return Result(check, status, False, f"Expected HTTP {check.expect}, got {status}", body)
    if check.contains and check.contains not in body:
        return Result(check, status, False, f"Response missing {check.contains!r}", body)
    return Result(check, status, True, f"HTTP {status}", body)


def _execute(base_url, check, before_each):
    try:
        values = before_each(check) if before_each else {}
    except RuntimeError as error:
        return Result(check, None, False, str(error), "\n".join(getattr(before_each, "notes", ())))
    if values:
        check = replace(
            check,
            path=check.path.format_map(values),
            headers={key: formatted for key, value in (check.headers or {}).items() if (formatted := value.format_map(values)).strip() != "Bearer"},
        )
    result = run_check(base_url, check)
    if not result.passed and getattr(before_each, "notes", None):
        result.body += "\n" + "\n".join(before_each.notes)
    return result


def main(base_url, checks, argv=None, before_each=None, notice=None):
    """Run interactively, or pass --all for a script-friendly summary."""
    import argparse

    parser = argparse.ArgumentParser(description="Run HTTP smoke checks against a running API")
    parser.add_argument("--all", action="store_true", help="run every check without the TUI")
    parser.add_argument("--url", default=base_url, help="API base URL")
    args = parser.parse_args(argv)
    if not checks:
        parser.error("no smoke checks configured")
    if args.all:
        if notice:
            print(notice)
        results = []
        for check in checks:
            results.append(_execute(args.url, check, before_each))
        for result in results:
            marker = "PASS" if result.passed else "FAIL"
            code = str(result.status) if result.status is not None else "---"
            suffix = "" if result.passed else f" — {result.detail}"
            print(f"{marker}  HTTP {code}  {result.check.name}{suffix}")
        print(f"{sum(result.passed for result in results)}/{len(results)} passed")
        return 0 if all(result.passed for result in results) else 1
    try:
        import curses
        from .ui import tui
        curses.wrapper(tui, args.url, checks, before_each, notice)
    except curses.error as error:
        parser.error(f"terminal cannot display the TUI: {error}; try --all")
    return 0
