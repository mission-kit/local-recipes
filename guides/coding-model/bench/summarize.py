#!/usr/bin/python3
"""Summarize ab_bench.py output: mean, sample standard deviation and raw values.

Usage: summarize.py <out-dir> [<out-dir> ...]   (e.g. the speculative and the --speculative off pass)
Writes summary.md and summary.json next to the first directory's data, and prints summary.md.
"""
import json
import os
import statistics
import sys
from collections import defaultdict

METRICS = [  # (key, label, where): client-side as upstream tools/bench, then Gufo's own line
  ("decode_tok_s", "decode tok/s (client)", "client"),
  ("prefill_tok_s", "prefill tok/s (client)", "client"),
  ("ttft_s", "first token s (client)", "client"),
  ("completion_tokens", "output tokens", "client"),
  ("decode_tps", "decode tok/s (Gufo)", "server"),
  ("acceptance_pct", "MTP acceptance %", "server"),
  ("accepted_per_round", "MTP tokens accepted per draft round", "derived"),
  ("cached_tokens", "cached prompt tokens", "server"),
]


def load(dirs):
  requests, runs, missing = [], [], []
  for d in dirs:
    if not os.path.exists(os.path.join(d, "runs.jsonl")):
      missing.append(d)
      continue
    with open(os.path.join(d, "requests.jsonl")) as handle:
      requests += [json.loads(line) for line in handle if line.strip()]
    with open(os.path.join(d, "runs.jsonl")) as handle:
      runs += [json.loads(line) for line in handle if line.strip()]
  return requests, runs, missing


def gaps(runs, missing):
  """Why the data is not a full comparison: passes with no data or too few valid runs, and runs whose
  RAM prompt cache Gufo trimmed at load, so the recipe did not run with the memory it asks for."""
  out = [f"no data in {d}: that pass did not run" for d in missing]
  valid, planned = defaultdict(int), {}
  for r in runs:
    tag = r.get("tag", r["speculative"])
    if r.get("planned_runs"):
      planned[tag] = r["planned_runs"]
    if not r.get("discarded") and r.get("valid", True):
      valid[(tag, r["label"])] += 1
      asked, given = r.get("cache_requested_bytes"), r.get("cache_granted_bytes")
      if asked and given < asked:
        out.append(f"pass {tag}, run {r['run']} {r['label']}: RAM cache trimmed to {given >> 20} of {asked >> 20} MiB")
  for tag, count in sorted(planned.items()):
    for label in "AB":
      if valid[(tag, label)] < count:
        out.append(f"pass {tag}, {label}: {valid[(tag, label)]} of {count} measured runs")
  return out


def value(req, key, where):
  # Prefill speed only means something when no prompt token came from the cache.
  if key in ("prefill_tok_s", "ttft_s") and ((req.get("server") or {}).get("cached_tokens") or 0) > 0:
    return None
  if where == "derived":
    server = req.get("server") or {}
    return round(server["draft_accepted"] / server["draft_rounds"], 2) if server.get("draft_rounds") else None
  return (req.get("server") or {}).get(key) if where == "server" else req.get(key)


def stats(values):
  values = [v for v in values if isinstance(v, (int, float))]
  if not values:
    return None
  return {"n": len(values), "mean": round(statistics.fmean(values), 2),
          "sd": round(statistics.stdev(values), 2) if len(values) > 1 else None, "raw": values}


def fmt(s):
  if not s:
    return "n/a"
  return f"{s['mean']:.1f} ± {s['sd']:.1f}" if s["sd"] is not None else f"{s['mean']:.1f}"


def main(dirs):
  requests, runs, missing = load(dirs)
  if not runs:
    sys.exit(f"no runs in {', '.join(dirs)}")
  dirs = [d for d in dirs if d not in missing]
  problems = gaps(runs, missing)
  measured = [r for r in requests if not r.get("discarded") and r.get("valid", True)]
  invalid_runs = [r for r in runs if not r.get("valid", True)]
  cached = sum(1 for r in measured if ((r.get("server") or {}).get("cached_tokens") or 0) > 0)
  expected_n = {}
  for r in runs:
    if not r.get("discarded") and r.get("valid", True):
      key = (r.get("tag", r["speculative"]), r["label"])
      expected_n[key] = expected_n.get(key, 0) + 1
  recipes = {r["label"]: r["recipe"] for r in measured}
  by_prompt = defaultdict(list)
  for r in measured:
    by_prompt[(r.get("tag", r["speculative"]), r["category"], r["prompt_id"], r["label"])].append(r)
  summary = {"recipes": recipes, "per_prompt": [], "per_category": [], "runs": runs, "cached_requests": cached,
             "gaps": problems}
  for (spec, cat, pid, label), rows in sorted(by_prompt.items()):
    if len(rows) != expected_n.get((spec, label)):
      sys.exit(f"{spec} {label} {pid}: {len(rows)} values for {expected_n.get((spec, label))} valid runs")
    entry = {"speculative": spec, "category": cat, "prompt_id": pid, "label": label,
             "distinct_outputs": len({r["output_sha256"] for r in rows})}
    for key, _, where in METRICS:
      entry[key] = stats([value(r, key, where) for r in rows])
    summary["per_prompt"].append(entry)
  # Category level: the mean of each run's per-prompt values, so each run counts once (n = runs).
  by_cat_run = defaultdict(list)
  for r in measured:
    by_cat_run[(r.get("tag", r["speculative"]), r["category"], r["label"], r["run"])].append(r)
  cats = defaultdict(dict)
  for (spec, cat, label, run), rows in by_cat_run.items():
    for key, _, where in METRICS:
      vals = [v for v in (value(r, key, where) for r in rows) if isinstance(v, (int, float))]
      if vals:
        cats[(spec, cat, label)].setdefault(key, []).append(statistics.fmean(vals))
  for (spec, cat, label), per_key in sorted(cats.items()):
    summary["per_category"].append({"speculative": spec, "category": cat, "label": label,
                                    **{k: stats(v) for k, v in per_key.items()}})

  varied = sorted({(e["speculative"], e["label"], e["prompt_id"]) for e in summary["per_prompt"] if e["distinct_outputs"] > 1})
  if varied:
    repeat = ("Some prompts did not get the same text in every run, so their SD also holds the change of text: "
              + ", ".join(" ".join(v) for v in varied) + ".")
  else:
    repeat = "Every prompt got the same text in every run of a recipe, so the SD is machine noise."
  lines = [f"A = `{recipes.get('A')}`, B = `{recipes.get('B')}`. Mean ± sample SD over measured runs "
           f"(category rows: n = runs, each run's mean over the category's prompts). {repeat} The per-prompt table "
           "shows the spread across texts.", ""]
  if problems:
    lines = ["**NOT A FULL COMPARISON:**", "", *(f"- {p}" for p in problems), "", *lines]
  for spec in sorted({e["speculative"] for e in summary["per_category"]}):
    lines += [f"### pass: {spec}", "",
              "| category | metric | A | B | B→A |", "|---|---|---|---|---|"]
    for cat in ("short", "long", "edit"):
      a = next((e for e in summary["per_category"] if e["speculative"] == spec and e["category"] == cat and e["label"] == "A"), None)
      b = next((e for e in summary["per_category"] if e["speculative"] == spec and e["category"] == cat and e["label"] == "B"), None)
      if not a or not b:
        continue
      for key, label, _ in METRICS:
        if key == "prefill_tok_s" and cat != "long":
          continue
        sa, sb = a.get(key), b.get(key)
        delta = f"{(sa['mean'] / sb['mean'] - 1) * 100:+.1f}%" if sa and sb and sb["mean"] else ""
        lines.append(f"| {cat} | {label} | {fmt(sa)} | {fmt(sb)} | {delta} |")
    lines += ["", "Per prompt (decode tok/s client, MTP acceptance %, output tokens; raw values in summary.json):", "",
              "| prompt | A decode | B decode | A accept | B accept | A tokens | B tokens |", "|---|---|---|---|---|---|---|"]
    pids = sorted({(e["category"], e["prompt_id"]) for e in summary["per_prompt"] if e["speculative"] == spec})
    for cat, pid in pids:
      row = {e["label"]: e for e in summary["per_prompt"] if e["speculative"] == spec and e["prompt_id"] == pid}
      cell = lambda l, k: fmt((row.get(l) or {}).get(k))
      lines.append(f"| {pid} | {cell('A', 'decode_tok_s')} | {cell('B', 'decode_tok_s')} | {cell('A', 'acceptance_pct')} | "
                   f"{cell('B', 'acceptance_pct')} | {cell('A', 'completion_tokens')} | {cell('B', 'completion_tokens')} |")
    lines.append("")
  flags = {}
  for r in runs:
    flags.setdefault((r["recipe"], r.get("tag", r["speculative"])), (r["image"], r["server_args"]))
  lines += ["### engine and flags", ""]
  for (recipe, spec), (image, args) in sorted(flags.items()):
    lines.append(f"- `{recipe}` ({spec}): `{image}` `{' '.join(args)}`")
  issues = [r for r in runs if r.get("jobs_started_during_run")]
  lines += ["", f"Runs: {len(runs)} ({sum(1 for r in runs if r.get('discarded'))} discarded warm-up, "
            f"{len(invalid_runs)} invalid and left out). Runs with a scheduled job starting inside: {len(issues)}. "
            f"Requests with cached prompt tokens (left out of prefill and first-token figures): {cached}."]
  # Raw values without the model's text: one row per measured request.
  import csv
  with open(os.path.join(dirs[0], "raw.csv"), "w", newline="") as handle:
    out = csv.writer(handle)
    cols = ["tag", "label", "recipe", "run", "category", "prompt_id", "prompt_tokens", "completion_tokens", "ttft_s",
            "prefill_tok_s", "decode_tok_s", "total_s", "output_sha256"]
    scols = ["cached_tokens", "decode_tps", "prefill_tps", "draft_proposed", "draft_accepted", "draft_rounds", "acceptance_pct"]
    out.writerow(cols + ["server_" + c for c in scols])
    for r in sorted(measured, key=lambda r: (r.get("tag", r["speculative"]), r["run"], r["label"], r["prompt_id"])):
      out.writerow([r.get("tag", r["speculative"]) if c == "tag" else r.get(c) for c in cols]
                   + [(r.get("server") or {}).get(c) for c in scols])
  text = "\n".join(lines) + "\n"
  with open(os.path.join(dirs[0], "summary.md"), "w") as handle:
    handle.write(text)
  with open(os.path.join(dirs[0], "summary.json"), "w") as handle:
    json.dump(summary, handle, indent=1)
  print(text)


if __name__ == "__main__":
  if len(sys.argv) < 2:
    sys.exit(__doc__)
  main(sys.argv[1:])
