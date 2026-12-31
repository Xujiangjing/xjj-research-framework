#!/bin/sh
# SessionStart hook: every Bash command of the session uses the project's .venv.
# Claude Code sources $CLAUDE_ENV_FILE before each command.
root=${CLAUDE_PROJECT_DIR:-$(cd "$(dirname "$0")/../.." && pwd)}
if [ ! -x "$root/.venv/bin/python" ]; then
    echo "The project has no .venv. Create it with: uv venv .venv && uv pip install -p .venv/bin/python -r requirements.txt"
    exit 0
fi
[ -n "$CLAUDE_ENV_FILE" ] || exit 0
quoted=$(printf %s "$root/.venv" | sed "s/'/'\\\\''/g")
cat >> "$CLAUDE_ENV_FILE" <<EOF
export VIRTUAL_ENV='$quoted'
case "\$PATH" in "\$VIRTUAL_ENV/bin":*) ;; *) export PATH="\$VIRTUAL_ENV/bin:\$PATH" ;; esac
unset PYTHONHOME
EOF
