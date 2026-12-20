#!/usr/bin/env bash
# run.sh: checks the catalog files and guides this repo ships. No network, no model, no omarchy
# install.
#
#   1. every recipes/*.toml and measurements/*.toml parses as TOML
#   2. every recipe declares at least one [[hardware]] whose `measured` file exists
#   3. every measurement's `recipe` field matches the recipe file it belongs to
#   4. every folder in guides/ has README.md and AGENTS.md, linked from the root README.md and AGENTS.md
#   5. every relative link in a Markdown file points at a file or folder that exists in the repo
#
# Exit status: 0 clean, 1 findings.
set -uo pipefail

ROOT=$(cd "$(dirname "$0")/.." && pwd)

python3 - "$ROOT" <<'PY'
import pathlib, re, sys, tomllib

root = pathlib.Path(sys.argv[1])
failures = []

recipes = sorted((root / "recipes").glob("*.toml"))
measurements = sorted((root / "measurements").glob("*.toml"))

if not recipes:
    failures.append("recipes/: no recipe files found")

parsed = {}
for path in recipes + measurements:
    try:
        with path.open("rb") as fh:
            parsed[path] = tomllib.load(fh)
    except tomllib.TOMLDecodeError as exc:
        failures.append(f"{path.relative_to(root)}: bad TOML: {exc}")

recipe_ids = {p.stem for p in recipes}
referenced = set()

for path in recipes:
    if path not in parsed:
        continue
    data = parsed[path]
    measured_files = [hw.get("measured") for hw in data.get("hardware", []) if hw.get("measured")]
    if not measured_files:
        failures.append(f"{path.relative_to(root)}: no [[hardware]] entry declares a measured file")
    for rel in measured_files:
        target = root / rel
        if not target.is_file():
            failures.append(f"{path.relative_to(root)}: measured file missing: {rel}")
        else:
            referenced.add(target.resolve())

for path in measurements:
    if path not in parsed:
        continue
    recipe = parsed[path].get("recipe")
    if recipe not in recipe_ids:
        failures.append(f"{path.relative_to(root)}: recipe '{recipe}' does not match any file in recipes/")
    if path.resolve() not in referenced:
        failures.append(f"{path.relative_to(root)}: not referenced by any recipe")

guides = sorted(p for p in (root / "guides").glob("*") if p.is_dir())
if not guides:
    failures.append("guides/: no guides found")

LINK = re.compile(r"\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
FENCE = re.compile(r"^(```|~~~).*?^\1[ \t]*$", re.M | re.S)
linked = {}
documents = [p for p in sorted(root.rglob("*.md")) if ".git" not in p.relative_to(root).parts]
for path in documents:
    text = FENCE.sub("", path.read_text(encoding="utf-8"))
    linked[path] = set()
    for href in LINK.findall(text):
        if re.match(r"[a-z][a-z0-9+.-]*:|#", href, re.I):
            continue
        target = (path.parent / href.split("#")[0]).resolve()
        linked[path].add(target)
        if not target.is_relative_to(root.resolve()) or not target.exists():
            failures.append(f"{path.relative_to(root)}: broken link: {href}")

for guide in guides:
    for name in ("README.md", "AGENTS.md"):
        page = guide / name
        if not page.is_file():
            failures.append(f"{guide.relative_to(root)}: {name} missing")
        elif page.resolve() not in linked.get(root / name, set()):
            failures.append(f"{name}: no link to {page.relative_to(root)}")

for failure in failures:
    print(failure, file=sys.stderr)

if failures:
    sys.exit(1)
print(f"catalog check: clean ({len(recipe_ids)} recipe(s), {len(measurements)} measurement(s))")
print(f"guide check: clean ({len(guides)} guide(s), {len(documents)} Markdown file(s))")
PY
