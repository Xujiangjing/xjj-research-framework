#!/bin/sh
# Run in a personal checkout. No credentials, remote changes or research writes.
set -eu
cd "$(dirname "$0")"
for tool in git ssh-keygen python3; do
    command -v "$tool" >/dev/null 2>&1 || {
        echo "Missing $tool. See QUICKSTART.md." >&2
        exit 1
    }
done
if [ ! -x .venv/bin/python ]; then
    if [ -e .venv ]; then
        echo "Existing .venv has no Python executable. Check it before retrying." >&2
        exit 1
    fi
    if command -v uv >/dev/null 2>&1; then
        uv venv --python 3.12 .venv
    else
        "${PYTHON:-python3}" -m venv .venv
    fi
fi
py=.venv/bin/python
"$py" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else "Use Python 3.12 in your virtual environment.")'
if command -v uv >/dev/null 2>&1; then
    uv pip install --python "$py" -r requirements.txt
    uv pip check --python "$py"
else
    "$py" -m pip install -r requirements.txt
    "$py" -m pip check
fi
"$py" scripts/lab.py validate
"$py" scripts/memory.py check
"$py" scripts/advisory.py check docs/advisory-example.json
"$py" -m pytest -q
if ! git ls-files --error-unmatch scripts/lab.py >/dev/null 2>&1; then
    echo "Before using research agents, review and commit the clean framework in a private Git workspace. See QUICKSTART.md."
fi
echo "Setup complete. No live project or credentials required."
