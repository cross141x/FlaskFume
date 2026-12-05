# Smoke test

To install the launcher from this checkout, run `mkdir -p ~/.local/bin && ln -sf "$PWD/smoke-test" ~/.local/bin/smoke-test` and make sure `~/.local/bin` is on your PATH.

From a Flask project root, run `smoke-test`. The tool lives in this folder, outside your project. It uses the project's `venv` or `.venv` when present, reads its `.env`, imports a Flask app, starts a temporary local HTTP server, and calls routes with `curl`.

It reads Flask's route table to find methods and path parameters, then inspects route functions and local service calls for JSON body fields. It generates sample values, discovers register/login routes to obtain a token, and creates resource IDs through collection POST routes. For a Flask-SQLAlchemy app with a single SQLite engine, the local runner redirects that engine to a temporary database and exercises each registered GET, POST, PUT, PATCH and DELETE route. This includes SQLite URLs set directly in Python. The project code and development database are untouched. Tokens and secrets are hidden from displayed responses.

For a disposable local app using another storage setup, `smoke-test --writes` enables the same HTTP methods. These requests can change its configured data.

Press `a` to run every check, Enter to rerun the selected check, and `q` to quit. Each result shows the actual HTTP status code. For a printed result and exit code, use `smoke-test --all`. To target an already running server, use `smoke-test --url http://127.0.0.1:5001`. If app discovery fails, supply `--app package.module:app` (or `:create_app`).

If the Flask app cannot load, the command reports the entry point, project file and line, original exception, and traceback before exiting. A directory with no app gets a separate "No Flask app found" message.

If `.env` contains `SMOKE_TOKEN`, `API_TOKEN`, `ACCESS_TOKEN`, or `BEARER_TOKEN`, its value is available for basic GET checks. Other environment variables are available to the application during import. If an isolated SQLite database cannot be confirmed, the tool limits itself to GET routes without path parameters; a protected route's 401 or 403 then counts as a reachable auth gate.

The reusable Python API is `from smoke_test import Check, flask_get_checks, main, run_check`. Set `PYTHONPATH` to the absolute path of this checkout when importing it from a project that has not installed this package. Source inspection is best effort: unusual validation, authentication, or database setup may require an explicit project fixture. The tool reports non-success HTTP codes as failures instead of claiming full coverage. Other frameworks need their own route discovery implementation.
