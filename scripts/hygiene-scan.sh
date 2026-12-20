#!/usr/bin/env bash
# hygiene-scan.sh [DIR]: fails when the tree holds something a public repo must not ship.
#
# Rules (text files only, .git skipped, also as the file a worktree has):
#   secret   Anthropic/GitHub/GitLab/Slack/AWS token shapes and private key headers
#   email    e-mail addresses, except example.com/.org/.net and noreply addresses
#   ipv4     IPv4 addresses, except 127.0.0.1, 0.0.0.0, the documentation ranges 192.0.2.0/24,
#            198.51.100.0/24, 203.0.113.0/24 and 100.64.x.x examples
#   path     personal home paths (/home/<name>, /Users/<name>)
#   deny     every line of the file named by HYGIENE_DENYLIST (case-insensitive, literal), so you can
#            check for your real host, account and project names without committing them
#
# Findings print as path:line [rule]; the matched text is never printed, so a leaked token does not
# end up in a CI log. Exit status: 0 clean, 1 findings.
set -uo pipefail

ROOT=${1:-$(cd "$(dirname "$0")/.." && pwd)}
found=0

report() { # rule, then "path:line:match" lines on stdin, filtered by an optional allow regex on the match
  local rule=$1 allow=${2:-} line m
  while IFS= read -r line; do
    m=${line#*:*:}
    if [ -n "$allow" ] && printf '%s\n' "$m" | grep -qE "$allow"; then continue; fi
    printf '%s [%s]\n' "${line%%:*}:$(printf '%s' "${line#*:}" | cut -d: -f1)" "$rule"
    found=1
  done
}

scan() { # rule, extended regex, optional allow regex
  report "$1" "${3:-}" < <(grep -rnIoE --exclude-dir=.git --exclude=.git -e "$2" "$ROOT" 2>/dev/null)
}

scan secret 'sk-ant-[A-Za-z0-9_-]{20,}|(ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}|glpat-[A-Za-z0-9_-]{20,}|xox[abposr]-[A-Za-z0-9-]{10,}|AKIA[0-9A-Z]{16}|-----BEGIN[A-Z ]*PRIVATE KEY'
scan email '[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}' \
  '(@([A-Za-z0-9-]+\.)*example\.(com|org|net)$|noreply)'
# ipv4: take every whole run of dotted numbers, then let through the allowed addresses and anything that
# can't be an address (more than four parts, or a part longer than three digits, e.g. version strings).
scan ipv4 '[0-9]+(\.[0-9]+){3,}' \
  '^(127\.0\.0\.1|0\.0\.0\.0|192\.0\.2\.[0-9]{1,3}|198\.51\.100\.[0-9]{1,3}|203\.0\.113\.[0-9]{1,3}|100\.64\.[0-9]{1,3}\.[0-9]{1,3})$|^[0-9]+(\.[0-9]+){4,}$|[0-9]{4,}'
scan path '(^|[^A-Za-z0-9._/-])/(home|Users)/[A-Za-z0-9._-]+'

if [ -n "${HYGIENE_DENYLIST:-}" ]; then
  if [ ! -r "${HYGIENE_DENYLIST}" ]; then
    echo "hygiene-scan: HYGIENE_DENYLIST=$HYGIENE_DENYLIST is not readable" >&2
    exit 2
  fi
  terms=$(mktemp)
  trap 'rm -f "$terms"' EXIT
  grep -v '^[[:space:]]*$' "$HYGIENE_DENYLIST" > "$terms" || true
  if [ -s "$terms" ]; then
    report deny < <(grep -rnIiF --exclude-dir=.git --exclude=.git -f "$terms" "$ROOT" 2>/dev/null)
  fi
fi

if [ "$found" -ne 0 ]; then
  echo "hygiene-scan: findings above; fix them before pushing" >&2
  exit 1
fi
echo "hygiene-scan: clean"
