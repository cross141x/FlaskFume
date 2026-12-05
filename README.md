# FlaskFUME

**Test a Flask API from its project root, any path, or a running localhost server.** FlaskFUME reads your app’s route table, starts an isolated local server (or attaches to one already running), and sends real HTTP requests with curl inside a responsive **Textual** terminal dashboard.

![FlaskFUME wide dashboard showing passing checks, method coverage, and syntax-highlighted JSON response](docs/images/dashboard.png)

[Quick start](#quick-start) · [Responsive side-by-side view](#responsive-side-by-side-view) · [Running write checks](#running-write-checks) · [Run-all report](#run-all-report) · [Troubleshooting](#troubleshooting)

## Quick start

You’ll need Git, curl, and Python 3.10+ in a macOS or Linux terminal. Install your Flask app’s dependencies in its usual Python environment.

**1. Clone and install `ffume` once.**

```sh
git clone https://github.com/cross141x/FlaskFume.git
cd FlaskFume
./install.sh
```

`install.sh` creates an isolated `.venv` inside the FlaskFUME directory for its Textual UI, symlinks `ffume` into `~/.local/bin` (override with `BIN_DIR=/usr/local/bin ./install.sh`), and leaves your Flask projects' virtual environments untouched. If your shell can’t find `ffume`, add `export PATH="$HOME/.local/bin:$PATH"` to your shell config.

**2. Launch `ffume` from anywhere.**

```sh
# From inside a Flask project
cd /path/to/your/flask-project
ffume

# Point directly at a Flask project path from any directory
ffume -p ~/Projects/recipe-box-api

# Auto-detect an already-running localhost Flask server
ffume --url

# Connect to a specific running server URL
ffume --url http://localhost:5001
```

The launcher uses the target project's `venv` or `.venv` if present, reads its `.env`, and starts the app on an available loopback port (or connects directly to `--url`).

| Dashboard key | Action |
| --- | --- |
| ↑ / ↓ or **k** / **j** (or click) | Select a route |
| **Enter** | Send one request and inspect its response |
| **A** or **a** | Run all scheduled checks sequentially |
| **[** / **]** or **PgUp** / **PgDn** | Page through the selected response |
| **q** or **Esc** | Quit (or stop an active run) |

## Responsive side-by-side view

Resize your terminal into a narrow split beside your editor and FlaskFUME automatically switches to a stacked vertical layout without truncating routes or responses:

<img src="docs/images/dashboard-slim.png" alt="FlaskFUME slim vertical dashboard for running beside a terminal or editor" width="420">

## Running write checks

FlaskFUME inspects route handlers and local helpers for common JSON fields. For a route such as `PATCH /recipes/<int:recipe_id>`, it can create a fixture through the collection endpoint and use the returned ID. When it recognizes registration and login routes, it can also obtain a bearer token. Custom validation and sign-in flows may need hand-written checks.

| Target | Command | What runs |
| --- | --- | --- |
| Local Flask app with a single Flask-SQLAlchemy SQLite engine | `ffume` | GET, POST, PUT, PATCH, and DELETE routes against a temporary database |
| Local Flask app at another path | `ffume -p ~/Projects/recipe-box-api` | Discovers and tests routes from the given project directory |
| Local app with another storage setup | `ffume` | GET routes without path parameters. Skipped routes are reported. |
| Disposable local app, including one using raw SQLite | `ffume --writes` | Enables write requests against that app’s configured storage |
| Already-running localhost server (auto-detect) | `ffume --url` | Finds a live localhost server (skipping macOS AirPlay on 5000) and tests its routes |
| Specific running server URL | `ffume --url http://localhost:5001` | Connects directly to the given URL (uses local routes if in a project or with `-p`, otherwise probes live/OpenAPI routes) |

> **Use disposable data with `--writes`.** A successful DELETE removes a record. Even with a temporary database, application side effects such as sending email still follow your app's configuration.

## Run-all report

Press **A** from the dashboard. The full-screen report lists each check in execution order with pass/fail badges, HTTP status pills, and pretty-printed syntax-highlighted JSON responses.

![FlaskFUME Run All Report showing 10 passing checks with syntax-highlighted JSON](docs/images/run-all.png)

Scroll with **↑** / **↓** (or mouse wheel), page with **PgUp** / **PgDn**, and press **Enter** to return to the dashboard. For a plain terminal summary or CI script, run:

```sh
ffume --all
```

The summary command exits with `0` if all scheduled checks pass and `1` if any check fails.

## Troubleshooting

- **App won’t load?** Read the startup diagnostic for the entry point, file, line, and original Python exception. For a custom entry point, pass `ffume --app mypackage:create_app`.
- **HTTP 401 on a read check?** Supply a bearer token through `SMOKE_TOKEN` in your environment or the project's `.env`.
- **No HTTP status?** Inspect the response detail. Setup can fail before the request is sent if a collection endpoint doesn't return a usable resource ID.

Run `ffume --help` for all available flags.
