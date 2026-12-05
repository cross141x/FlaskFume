"""Discover Flask routes and build isolated HTTP smoke requests."""

import ast
import inspect
import json
import os
from pathlib import Path
import re
import secrets
import sys
import textwrap

from .runner import Check, run_check


METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE")
SUCCESS = (200, 201, 202, 204)
PARAM = re.compile(r"<(?:(int|float|uuid|path|string):)?([^>]+)>")


def isolate_database_environment(directory):
    """Point conventional local SQLite environment variables at temporary files."""
    changed = False
    for key, value in list(os.environ.items()):
        upper = key.upper()
        if not ("DATABASE" in upper or upper in {"DB_PATH", "DB_URI"}) or any(part in upper for part in ("PASSWORD", "USER", "HOST", "PORT", "SECRET", "TOKEN")):
            continue
        if value.startswith("sqlite:///"):
            os.environ[key] = "sqlite:///" + str(directory / (key.lower() + ".sqlite"))
        elif "://" not in value and value and not value.startswith("/") and not value.startswith("~"):
            os.environ[key] = str(directory / (key.lower() + ".sqlite"))
        elif "://" not in value and value and (value.startswith("/") or value.startswith("~")):
            os.environ[key] = str(directory / (key.lower() + ".sqlite"))
        else:
            continue
        changed = True
    if changed and "JWT_SECRET" in os.environ:
        os.environ["JWT_SECRET"] = secrets.token_hex(32)
    return changed


def isolated_db(app, directory):
    uri = app.config.get("SQLALCHEMY_DATABASE_URI", "")
    if not isinstance(uri, str) or not uri.startswith("sqlite:///"):
        return None
    location = Path(uri.removeprefix("sqlite:///"))
    if not location.is_relative_to(directory):
        return None
    return app.extensions.get("sqlalchemy")


def fields_from_view(view):
    """Inspect the route and local functions it calls for JSON body keys."""
    view = inspect.unwrap(view)
    fields = {}
    seen = set()

    def is_request_data(node, names):
        if isinstance(node, ast.Name):
            return node.id in names
        if isinstance(node, ast.Attribute):
            return isinstance(node.value, ast.Name) and node.value.id == "request" and node.attr in {"json", "form"}
        return (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and isinstance(node.func.value, ast.Name) and node.func.value.id == "request"
                and node.func.attr == "get_json")

    def record(key, default=None):
        if isinstance(key, ast.Constant) and isinstance(key.value, str):
            kind = "list" if isinstance(default, (ast.List, ast.Tuple)) else "dict" if isinstance(default, ast.Dict) else None
            fields[key.value] = kind or fields.get(key.value)

    def local(caller, called):
        if not inspect.isfunction(called):
            return False
        caller_file = inspect.getsourcefile(caller)
        called_file = inspect.getsourcefile(called)
        return bool(caller_file and called_file and Path(called_file).resolve().is_relative_to(Path.cwd().resolve()) and "site-packages" not in Path(called_file).parts)

    def visit(function, depth, incoming=()):
        marker = (function, tuple(sorted(incoming)))
        if marker in seen or depth > 2 or not inspect.isfunction(function):
            return
        seen.add(marker)
        try:
            tree = ast.parse(textwrap.dedent(inspect.getsource(function)))
        except (OSError, TypeError, SyntaxError):
            return
        names = set(incoming)
        for node in ast.walk(tree):
            if isinstance(node, (ast.Assign, ast.AnnAssign)):
                source = node.value
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                if source is not None and is_request_data(source, names):
                    names.update(target.id for target in targets if isinstance(target, ast.Name))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                receiver = node.func.value
                if is_request_data(receiver, names) and node.func.attr in {"get", "pop"} and node.args:
                    record(node.args[0], node.args[1] if len(node.args) > 1 else None)
                target = function.__globals__.get(receiver.id) if isinstance(receiver, ast.Name) else None
                called = getattr(target, node.func.attr, None) if inspect.ismodule(target) else None
                if local(function, called):
                    follow(called, node, depth, names)
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                called = function.__globals__.get(node.func.id)
                if local(function, called):
                    follow(called, node, depth, names)
            elif isinstance(node, ast.Subscript) and is_request_data(node.value, names):
                record(node.slice)

    def follow(called, node, depth, names):
        parameters = list(inspect.signature(called).parameters)
        incoming = {parameter for parameter, argument in zip(parameters, node.args)
                    if is_request_data(argument, names)}
        incoming.update(keyword.arg for keyword in node.keywords
                        if keyword.arg in parameters and is_request_data(keyword.value, names))
        visit(called, depth + 1, incoming)

    visit(view, 0)
    return fields


def sample_body(fields, purpose="case"):
    body = {}
    for field in sorted(fields):
        lower = field.lower()
        hint = fields.get(field) if isinstance(fields, dict) else None
        if hint == "list":
            value = []
        elif hint == "dict":
            value = {}
        elif "email" in lower:
            value = f"smoke_{purpose}@example.invalid"
        elif "username" in lower or lower == "user_name":
            value = f"smoke_{purpose}"
        elif "password" in lower:
            value = "SmokePass123!"
        elif lower in {"instructions", "description", "content", "ingredient"}:
            value = "smoke test"
        elif lower.startswith("is_") or lower.startswith("has_") or lower in {"enabled", "active", "public"}:
            value = True
        elif lower.endswith("_id") or lower in {"age", "count", "quantity"}:
            value = 1
        elif lower in {"price", "amount"}:
            value = 1.0
        elif lower in {"title", "name"}:
            value = f"Smoke {purpose}"
        else:
            value = "smoke"
        body[field] = value
    return body


def _path_template(rule):
    return PARAM.sub(lambda match: "{" + match.group(2) + "}", rule)


def discover_checks(app, allow_writes, read_headers=None):
    checks = []
    for rule in sorted(app.url_map.iter_rules(), key=lambda item: item.rule):
        if rule.rule.startswith("/static") or (rule.arguments and not allow_writes):
            continue
        view = app.view_functions.get(rule.endpoint)
        for method in METHODS:
            if method not in rule.methods or (method != "GET" and not allow_writes):
                continue
            fields = fields_from_view(view) if method in {"POST", "PUT", "PATCH"} else {}
            body = sample_body(fields)
            if any(word in rule.rule.lower() for word in ("login", "signin", "sign-in")):
                body = sample_body(fields, "setup")
            checks.append(Check(
                f"{method} {rule.rule}", method, _path_template(rule.rule),
                SUCCESS,
                json_body=body if method in {"POST", "PUT", "PATCH"} else None,
                headers={"Authorization": "Bearer {token}"} if allow_writes else read_headers,
            ))
    return checks


class FixtureBuilder:
    """Seed generic auth and resource IDs through discovered HTTP routes."""

    def __init__(self, app, db):
        self.app = app
        self.db = db
        self.base_url = ""
        self.initialized = False
        self.auth = None
        self.notes = []
        self.auth_notes = []
        self.rules = {(method, rule.rule): rule for rule in app.url_map.iter_rules() for method in METHODS if method in rule.methods}

    def _request(self, method, path, body=None, token=""):
        check = Check("setup", method, path, SUCCESS, json_body=body, headers={"Authorization": f"Bearer {token}"} if token else None)
        result = run_check(self.base_url, check, redact=False)
        try:
            data = json.loads(result.body)
        except (ValueError, TypeError):
            data = None
        return result, data

    def _body(self, rule, purpose="setup"):
        return sample_body(fields_from_view(self.app.view_functions[rule.endpoint]), purpose)

    @staticmethod
    def _value(data, names):
        """Find common JSON response values without depending on a project schema."""
        if isinstance(data, dict):
            for name in names:
                value = data.get(name)
                if value is not None and not isinstance(value, (dict, list)):
                    return value
            for value in data.values():
                if isinstance(value, (dict, list)):
                    found = FixtureBuilder._value(value, names)
                    if found is not None:
                        return found
        elif isinstance(data, list) and data:
            return FixtureBuilder._value(data[0], names)
        return None

    def _report(self, action, result):
        detail = result.detail
        try:
            parsed = json.loads(result.body)
        except (ValueError, TypeError):
            parsed = None

        def scrub(value):
            if isinstance(value, dict):
                return {key: "[redacted]" if any(word in key.lower() for word in ("password", "token", "secret", "key")) else scrub(item)
                        for key, item in value.items()}
            if isinstance(value, list):
                return [scrub(item) for item in value]
            return value

        body = json.dumps(scrub(parsed))[:200] if parsed is not None else ""
        sensitive = ["SmokePass123!"]
        sensitive.extend(str(value) for key, value in (result.check.json_body or {}).items()
                         if any(word in key.lower() for word in ("password", "token", "secret", "key")))
        sensitive.extend(value for key, value in os.environ.items() if value and len(value) >= 8
                         and any(word in key.upper() for word in ("PASSWORD", "TOKEN", "SECRET", "KEY")))
        for value in sensitive:
            if value:
                body = body.replace(value, "[redacted]")
        self.notes.append(f"{action}: {detail}" + (f" — {body}" if body else ""))

    def __call__(self, check):
        self.notes = []
        if self.db is not None and not self.initialized:
            with self.app.app_context():
                self.db.session.remove()
                self.db.create_all()
                self.initialized = True
        values = {"token": ""}
        resolved = set()
        route = check.name.split(" ", 1)[1]
        for converter, name in PARAM.findall(route):
            values[name] = "0" if converter in {"int", "float"} else "smoke"

        register = next((rule for (method, path), rule in self.rules.items() if method == "POST" and not rule.arguments and any(word in path.lower() for word in ("register", "signup", "sign-up"))), None)
        login = next((rule for (method, path), rule in self.rules.items() if method == "POST" and not rule.arguments and any(word in path.lower() for word in ("login", "signin", "sign-in", "token"))), None)
        if self.auth is None:
            if register and not register.arguments:
                result, data = self._request("POST", register.rule, self._body(register))
                if not result.passed and not (self.db is None and login and result.status == 409):
                    self._report(f"POST {register.rule}", result)
                elif not login:
                    values["token"] = self._value(data, ("access_token", "token", "jwt")) or ""
            if login and not login.arguments:
                result, data = self._request("POST", login.rule, self._body(login))
                if result.passed:
                    values["token"] = self._value(data, ("access_token", "token", "jwt")) or values["token"]
                    if not values["token"]:
                        self.notes.append(f"POST {login.rule}: response has no token")
                else:
                    self._report(f"POST {login.rule}", result)

            self.auth = values["token"]
            self.auth_notes = list(self.notes)
        else:
            values["token"] = self.auth
            self.notes.extend(self.auth_notes)

        for match in PARAM.finditer(route):
            name = match.group(2)
            prefix = route[:match.start()].rstrip("/")
            prefix = PARAM.sub(lambda item: "{" + item.group(2) + "}", prefix).format_map(values)
            template = route[:match.start()].rstrip("/")
            create = self.rules.get(("POST", template))
            if create:
                result, data = self._request("POST", prefix, self._body(create, "fixture_" + secrets.token_hex(4)), values["token"])
                if result.passed:
                    found = self._value(data, (name, "id"))
                    if found is not None:
                        values[name] = found
                        resolved.add(name)
                    else:
                        self.notes.append(f"POST {prefix}: response has no {name} or id")
                else:
                    self._report(f"POST {prefix}", result)
            if name not in resolved and ("GET", template) in self.rules:
                result, data = self._request("GET", prefix, token=values["token"])
                if result.passed:
                    found = self._value(data, (name, "id"))
                    if found is not None:
                        values[name] = found
                        resolved.add(name)
                else:
                    self._report(f"GET {prefix}", result)
            if name not in resolved:
                raise RuntimeError(f"smoke-test fixture: could not resolve {name} for {check.name}; no usable resource ID was returned")
        return values
