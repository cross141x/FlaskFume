# FlaskFume

**Smoke-test a Flask API from its project root.** FlaskFume reads the app’s route table, starts a local server, and sends real HTTP requests with curl. Select one endpoint to inspect its response, or press **A** to run the suite and read the results in order.

![FlaskFume dashboard showing seven passing checks across five HTTP methods, with a PATCH response selected](docs/images/dashboard.png)

[Quick start](#quick-start) · [Running write checks](#running-write-checks) · [Run-all report](#run-all-report) · [Troubleshooting](#troubleshooting)

## Quick start

You’ll need Git, curl, and Python 3.10+ with curses in a macOS or Linux terminal. Install your Flask app’s dependencies in its usual Python environment.

**1. Install the launcher once.**

```sh
git clone https://github.com/cross141x/FlaskFume.git
cd FlaskFume
mkdir -p ~/.local/bin
ln -sf "$PWD/smoke-test" ~/.local/bin/smoke-test
```

If your shell can’t find the command, add `export PATH="$HOME/.local/bin:$PATH"` to your shell configuration.

**2. Launch from the API you want to test.**

```sh
cd /path/to/your/flask-project
smoke-test
```

The launcher uses the project's `venv` or `.venv` if present, otherwise `python3` from your shell. FlaskFume reads the project's `.env` and starts the app on an available loopback port for the session.

| Dashboard key | Action |
| --- | --- |
| ↑ / ↓ or **k** / **j** | Select a route |
| **Enter** | Send one request and inspect its response |
| **A** or **a** | Run all scheduled checks sequentially |
| **[** / **]** | Page through the selected response |
| **q** | Quit |

## Running write checks

FlaskFume inspects route handlers and local helpers for common JSON fields. For a route such as `PATCH /items/<int:item_id>`, it can create an item through the collection endpoint and use the returned ID. When it recognizes registration and login routes, it can also obtain a bearer token. Custom validation and sign-in flows may need hand-written checks.

| Target | Command | What runs |
| --- | --- | --- |
| Local Flask app with a single Flask-SQLAlchemy SQLite engine | `smoke-test` | GET, POST, PUT, PATCH, and DELETE routes against a temporary database |
| Local app with another storage setup | `smoke-test` | GET routes without path parameters. Skipped routes are reported. |
| Disposable local app, including one using raw SQLite | `smoke-test --writes` | Enables write requests against that app’s configured storage |
| Already-running API | `smoke-test --url http://127.0.0.1:5001` | Discovers routes from the local project and sends read checks to the given URL |

> **Use disposable data with `--writes`.** A successful DELETE removes a record. Even with a temporary database, application side effects such as sending email still follow your app's configuration.

## Run-all report

Press **A** from the dashboard. The report lists each request in execution order with its method, resolved path, HTTP status, and response message or body when available. An empty `204` response takes just one line.

![Run-all report showing seven checks in order, including POST returning 201 and DELETE returning 204](docs/images/run-all.png)

Scroll with **↑** / **↓**, page with **PgUp** / **PgDn**, and press **Enter** to return to the dashboard. For a plain terminal summary or a script, run:

```sh
smoke-test --all
```

The summary command exits with `0` if all scheduled checks pass and `1` if a check fails.

## Troubleshooting

- **App won’t load?** Read the startup diagnostic for the entry point, file, line, and original Python exception. If your app uses a custom entry point, try `smoke-test --app mypackage:create_app`.
- **HTTP 401 on a read check?** Supply a bearer token through `SMOKE_TOKEN` in your environment or the project's `.env`.
- **No HTTP status?** Inspect the result detail. Setup can fail before the request is sent, for example if the collection endpoint doesn't return a usable resource ID.

Run `smoke-test --help` for the available flags.
