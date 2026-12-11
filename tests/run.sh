#!/usr/bin/env bash
# run.sh: checks the catalog files this repo ships. No network, no model, no omarchy install.
#
#   1. every recipes/*.toml and measurements/*.toml parses as TOML
#   2. every recipe declares at least one [[hardware]] whose `measured` file exists
#   3. every measurement's `recipe` field matches the recipe file it belongs to
#
# Exit status: 0 clean, 1 findings.
set -uo pipefail

ROOT=$(cd "$(dirname "$0")/.." && pwd)

python3 - "$ROOT" <<'PY'
import pathlib, sys, tomllib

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

for failure in failures:
    print(failure, file=sys.stderr)

if failures:
    sys.exit(1)
print(f"catalog check: clean ({len(recipe_ids)} recipe(s), {len(measurements)} measurement(s))")
PY
