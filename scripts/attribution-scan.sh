#!/usr/bin/env bash
# attribution-scan.sh FILE...: fails when a text credits a coding agent as its author.
#
# The patterns are scripts/attribution-patterns.txt, one POSIX ERE per line, matched without regard to
# case: agent Co-Authored-By trailers, *-session trailers, agent session URLs, and a line that starts
# with "generated/made/written ... with/by <tool>". They are the agent-kit git hook's list
# (git-hooks/prepare-commit-msg --list, at e891d8a9). A model or tool named in running text, such as
# a benchmark that compares models, does not match.
#
# CI runs it on a pull request's body and on every commit message in it. Findings print as
# file:line: text [attribution]. Exit status: 0 clean, 1 findings, 2 usage or read error.
set -uo pipefail

patterns="$(cd "$(dirname "$0")" && pwd)/attribution-patterns.txt"
if [ "$#" -eq 0 ]; then
  echo "usage: attribution-scan.sh FILE..." >&2
  exit 2
fi

found=0
for file in "$@"; do
  matches=$(grep -n -i -E -f "$patterns" -- "$file")
  case $? in
    0)
      while IFS= read -r line; do
        printf '%s:%s [attribution]\n' "$file" "$line"
      done <<< "$matches"
      found=1
      ;;
    1) ;;
    *)
      echo "attribution-scan: cannot read $file" >&2
      exit 2
      ;;
  esac
done

if [ "$found" -ne 0 ]; then
  echo "attribution-scan: agent attribution above; remove it from the PR body or reword the commits" >&2
  exit 1
fi
echo "attribution-scan: clean"
