#!/usr/bin/env bash
# PostToolUse hook: after Claude edits a Python file, compile it so syntax errors come straight back to Claude.
INPUT=$(cat)
FILE=$(printf '%s' "$INPUT" | python3 -c 'import json,sys; print(json.load(sys.stdin).get("tool_input",{}).get("file_path",""))' 2>/dev/null)
case "$FILE" in
  *.py)
    if ! OUT=$(python3 -m py_compile "$FILE" 2>&1); then
      echo "Python syntax error in $FILE:" >&2
      echo "$OUT" >&2
      exit 2
    fi ;;
esac
exit 0
