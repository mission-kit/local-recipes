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
  requests, runs = [], []
  for d in dirs:
    with open(os.path.join(d, "requests.jsonl")) as handle:
      requests += [json.loads(line) for line in handle if line.strip()]
    with open(os.path.join(d, "runs.jsonl")) as handle:
      runs += [json.loads(line) for line in handle if line.strip()]
  return requests, runs


def value(req, key, where):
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
  requests, runs = load(dirs)
  measured = [r for r in requests if not r.get("discarded")]
  recipes = {r["label"]: r["recipe"] for r in measured}
  by_prompt = defaultdict(list)
  for r in measured:
    by_prompt[(r.get("tag", r["speculative"]), r["category"], r["prompt_id"], r["label"])].append(r)
  summary = {"recipes": recipes, "per_prompt": [], "per_category": [], "runs": runs}
  for (spec, cat, pid, label), rows in sorted(by_prompt.items()):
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

  lines = [f"A = `{recipes.get('A')}`, B = `{recipes.get('B')}`. Mean ± sample SD over measured runs.", ""]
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
  issues = [r for r in runs if r.get("foreign_requests") or r.get("jobs_started_during_run")]
  lines += ["", f"Runs: {len(runs)} ({sum(1 for r in runs if r.get('discarded'))} discarded warm-up). "
            f"Runs with foreign requests or a scheduled job starting: {len(issues)}."]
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
