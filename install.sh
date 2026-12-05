#!/bin/sh
set -eu

# Portable installer for FlaskFUME (ffume) on macOS and Linux.
# Override the target bin directory with: BIN_DIR=/usr/local/bin ./install.sh

SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
BIN_DIR=${BIN_DIR:-"$HOME/.local/bin"}
LAUNCHER="$SCRIPT_DIR/ffume"
VENV_DIR="$SCRIPT_DIR/.venv"
REQ_FILE="$SCRIPT_DIR/requirements.txt"

if [ ! -f "$LAUNCHER" ]; then
    echo "FlaskFUME install error: launcher not found at $LAUNCHER" >&2
    exit 1
fi

if ! command -v curl >/dev/null 2>&1; then
    echo "FlaskFUME warning: 'curl' was not found on your PATH. Install curl before running ffume." >&2
fi

# Find Python 3.10+
PYTHON_BIN=""
for candidate in "$(command -v python3 || true)" /opt/homebrew/bin/python3 /usr/local/bin/python3; do
    if [ -n "$candidate" ] && [ -x "$candidate" ]; then
        if "$candidate" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null; then
            PYTHON_BIN=$candidate
            break
        fi
    fi
done

if [ -z "$PYTHON_BIN" ]; then
    echo "FlaskFUME install error: Python 3.10+ is required." >&2
    exit 1
fi

# Create isolated UI virtual environment and install Textual
if [ ! -x "$VENV_DIR/bin/python" ]; then
    echo "Creating isolated FlaskFUME environment in $VENV_DIR..."
    "$PYTHON_BIN" -m venv "$VENV_DIR"
fi

if [ -f "$REQ_FILE" ]; then
    echo "Installing FlaskFUME UI dependencies..."
    "$VENV_DIR/bin/pip" install --quiet --disable-pip-version-check -r "$REQ_FILE"
fi

chmod +x "$LAUNCHER"
mkdir -p "$BIN_DIR"
ln -sf "$LAUNCHER" "$BIN_DIR/ffume"

# Remove legacy smoke-test symlink only if it points inside this repo
if [ -L "$BIN_DIR/smoke-test" ]; then
    old_target=$(readlink "$BIN_DIR/smoke-test" || true)
    case "$old_target" in
        "$SCRIPT_DIR"/*)
            rm -f "$BIN_DIR/smoke-test"
            ;;
    esac
fi

echo "Installed FlaskFUME launcher: $BIN_DIR/ffume -> $LAUNCHER"

case ":$PATH:" in
    *":$BIN_DIR:"*)
        echo "Ready! Run 'ffume --help' from any directory."
        ;;
    *)
        echo ""
        echo "Add $BIN_DIR to your PATH to run 'ffume' from anywhere:"
        echo "  export PATH=\"$BIN_DIR:\$PATH\""
        ;;
esac
