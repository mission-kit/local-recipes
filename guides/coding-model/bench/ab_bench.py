#!/usr/bin/python3
"""A/B decode benchmark for two Gufo recipes on one machine.

For each run it starts one recipe in a throwaway container built from the arguments of the
managed omarchy-local-ai unit (only --speculative may be changed), sends one discarded warm-up,
then every prompt in the prompt file in order, and stops the container. Run 0 of each recipe is a
whole discarded warm-up run. Runs alternate between the
recipes (A, B, A, B, ...). Each reload starts from an empty prompt cache.

Per request it records the client-side timings the upstream tools/bench computes (streamed,
temperature 0, thinking off) and the server's own line for that request (generated tokens, MTP
draft tokens proposed and accepted, cached prompt tokens).

Raw records go to <out>/requests.jsonl, one per request; <out>/runs.jsonl holds one record per
run (load time, flags, memory); summarize.py turns them into the report.
"""
import argparse
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request

UNIT = "omarchy-agent-local-model-{}.service"
CONTAINER = "bench-ab-{}"
KEY_FILE = os.path.expanduser("~/.config/omarchy/agent-local/key")
# Per load, discarded: a reply long enough to run speculative drafting, and a ~4K-token prompt that
# shares no prefix with any measured prompt (as upstream tools/bench warms up).
FILLER = "".join(f"Log line {i}: the service reported status ok after {i * 7 % 113} ms.\n" for i in range(300))
WARMUP = [("count", "Count from 1 to 60, separated by commas.", 128),
          ("filler", FILLER + "\nSummarize this log in one sentence.", 32)]
# Fields of Gufo's `[http] ... event=completed` line kept per request.
SERVER_FIELDS = ("prompt_tokens", "prefill_tokens", "generated_tokens", "finish", "cache", "cached_tokens",
                 "ttft_ms", "prefill_tps", "decode_tps", "draft_accepted", "draft_proposed", "draft_rounds",
                 "acceptance_pct", "duration_ms", "queue_ms", "request")


def log(msg):
  print(time.strftime("%H:%M:%S"), msg, file=sys.stderr, flush=True)


def run(cmd, **kw):
  return subprocess.run(cmd, capture_output=True, text=True, **kw)


def unit_args(recipe):
  """The podman options and the server arguments of the managed unit, as the generator wrote them."""
  text = run(["systemctl", "--user", "cat", UNIT.format(recipe)]).stdout
  if not text:
    raise SystemExit(f"no managed unit for {recipe}: run `omarchy models use {recipe}` first")
  values = {}
  for line in text.splitlines():
    if "=" in line and not line.startswith("#"):
      key, value = line.split("=", 1)
      values.setdefault(key, []).append(value)
  start = shlex.split(values["ExecStart"][0])
  image = values["Image"][0]
  server = shlex.split(values["Exec"][0])
  volume = start[start.index("-v") + 1].replace("%h", os.path.expanduser("~"))
  return {"image": image, "server": server, "volume": volume}


def server_flags(server, speculative):
  """The unit's server arguments with --speculative set to `speculative` (None keeps the recipe's)."""
  out = list(server)
  if speculative is not None:
    if "--speculative" in out:
      out[out.index("--speculative") + 1] = speculative
    else:
      out += ["--speculative", speculative]
  return out


def podman_cmd(recipe, unit, server, port):
  # The managed unit's own options, minus systemd integration (-d, --sdnotify, health checks), on its
  # own name and port so the managed service and its state stay untouched.
  return ["podman", "run", "--name", CONTAINER.format(recipe), "--replace", "--rm", "-d", "--pull", "never",
          "--ulimit", "memlock=-1:-1", "--group-add", "keep-groups", "--security-opt=no-new-privileges",
          "--device", "/dev/dri/renderD128", "--device", "/dev/kfd", "--cap-drop", "all", "--read-only",
          "--network", "omarchy-agent-local", "-v", unit["volume"], "--publish", f"127.0.0.1:{port}:8080",
          "--secret", "omarchy-agent-local-key,type=env,target=OMARCHY_LOCAL_KEY",
          "--secret", "omarchy-agent-local-key,type=env,target=GUFO_API_KEY",
          unit["image"], *server]


def http(url, key, body=None, timeout=1800):
  data = json.dumps(body).encode() if body is not None else None
  return urllib.request.urlopen(urllib.request.Request(
    url, data=data, headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"}), timeout=timeout)


def wait_ready(port, key, container, limit=600):
  start = time.monotonic()
  while time.monotonic() - start < limit:
    try:
      with http(f"http://127.0.0.1:{port}/ready", key, timeout=5) as response:
        if response.status == 200:
          return round(time.monotonic() - start, 1)
    except (urllib.error.URLError, ConnectionError, TimeoutError, OSError):
      pass
    if run(["podman", "container", "exists", container]).returncode != 0:
      raise SystemExit(f"{container} exited during load:\n" + run(["journalctl", "--user", "-n", "40", "-o", "cat"]).stdout)
    time.sleep(0.5)
  raise SystemExit(f"{container} not ready after {limit}s")


def chat(port, key, model, prompt, max_tokens):
  """One streamed request, timed as upstream tools/bench times it."""
  body = {"model": model, "messages": [{"role": "user", "content": prompt}], "max_tokens": max_tokens,
          "temperature": 0, "stream": True, "stream_options": {"include_usage": True},
          "chat_template_kwargs": {"enable_thinking": False}}
  start = time.monotonic()
  first, usage, chunks, text = None, None, 0, []
  with http(f"http://127.0.0.1:{port}/v1/chat/completions", key, body) as response:
    for raw in response:
      line = raw.decode(errors="replace").strip()
      if not line.startswith("data:") or line[5:].strip() == "[DONE]":
        continue
      event = json.loads(line[5:])
      usage = event.get("usage") or usage
      for choice in event.get("choices", []):
        delta = choice.get("delta", {})
        piece = delta.get("content") or delta.get("reasoning_content")
        if piece:
          first = first or time.monotonic()
          chunks += 1
          text.append(piece)
  end = time.monotonic()
  prompt_tokens = (usage or {}).get("prompt_tokens")
  completion = (usage or {}).get("completion_tokens", chunks)
  ttft = (first or end) - start
  decode = end - (first or end)
  out = "".join(text)
  return {
    "prompt_tokens": prompt_tokens,
    "completion_tokens": completion,
    "ttft_s": round(ttft, 3),
    "prefill_tok_s": round(prompt_tokens / ttft, 1) if prompt_tokens and ttft else None,
    "decode_tok_s": round((completion - 1) / decode, 1) if decode > 0 and completion > 1 else None,
    "total_s": round(end - start, 3),
    "output_sha256": hashlib.sha256(out.encode()).hexdigest()[:16],
    "output": out,
  }


def server_lines(container):
  """Gufo's completed-request lines, in order."""
  logs = subprocess.run(["podman", "logs", container], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True).stdout
  lines = []
  for line in logs.splitlines():
    if "[http]" in line and "event=completed" in line and "/v1/chat/completions" in line:
      fields = dict(re.findall(r"(\w+)=(\S+)", line))
      lines.append({k: num(fields[k]) for k in SERVER_FIELDS if k in fields})
  return lines, logs


def cache_grant(logs):
  """The RAM prompt cache Gufo asked for and was given at load, in bytes (None when it logged neither).

  Gufo trims the cache, without failing, when the host has too little free memory at load."""
  admission = re.search(r"event=ram_admission requested_bytes=(\d+).*?proposed_grant_bytes=(\d+)", logs)
  if not admission:
    return None, None
  return int(admission.group(1)), int(admission.group(2))


def num(value):
  for cast in (int, float):
    try:
      return cast(value)
    except ValueError:
      pass
  return value


def available_gib():
  with open("/proc/meminfo") as handle:
    return next(int(l.split()[1]) for l in handle if l.startswith("MemAvailable")) / 1048576


class MemSampler:
  def __init__(self):
    self.low, self.stop = None, threading.Event()
    self.thread = threading.Thread(target=self.loop, daemon=True)

  def loop(self):
    while not self.stop.is_set():
      avail = available_gib()
      self.low = avail if self.low is None else min(self.low, avail)
      self.stop.wait(0.5)

  def __enter__(self):
    self.thread.start()
    return self

  def __exit__(self, *exc):
    self.stop.set()
    self.thread.join()


ACTIVE = ("active", "activating", "deactivating", "reloading")


def busy(args):
  """What stops a run from starting: --guard-unit jobs that are running, --guard-file paths that
  exist, and less free memory than --min-available-gib."""
  out = [u for u in args.guard_unit if run(["systemctl", "--user", "is-active", u]).stdout.strip() in ACTIVE]
  out += [f for f in args.guard_file if os.path.exists(os.path.expanduser(f))]
  if args.min_available_gib:
    free = available_gib()
    if free < args.min_available_gib:
      out.append(f"{free:.1f} GiB available, --min-available-gib asks for {args.min_available_gib:g}")
  return out


def jobs_started(args, since):
  """The --guard-unit jobs that started since `since` (epoch seconds)."""
  if not args.guard_unit:
    return []
  cmd = ["journalctl", "--user", "--since", f"@{int(since)}", "-o", "short-unix", "--no-pager"]
  for unit in args.guard_unit:
    cmd += ["-u", unit]
  out = []
  for line in run(cmd).stdout.splitlines():
    if "Starting " in line or "Started " in line:
      out.append(line.split(" ", 1)[0] + " " + line.split(": ", 1)[-1][:100])
  return out


def wait_slots(args, expected_s):
  """Delay a run so that no --avoid-slot minute (e.g. 5/10: minute 5 of every 10) falls inside it."""
  if not args.avoid_slot:
    return
  shortest = min(int(x.split("/")[1]) for x in args.avoid_slot) * 60
  if expected_s + 150 > shortest:
    log(f"WARNING: a {int(expected_s)}s run cannot fit between slots {args.avoid_slot}; starting anyway (recorded)")
    return
  while True:
    now = time.time()
    end = now + expected_s + 60
    clash = None
    for slot in args.avoid_slot:
      minute, period = (int(x) for x in slot.split("/"))
      lt = time.localtime(now)
      t = now - lt.tm_sec - (lt.tm_min % period) * 60 + minute * 60  # this period's slot minute
      if t > now:
        t -= period * 60
      while t < end:
        if t + 60 > now:  # the slot minute [t, t + 60) overlaps [now, end)
          clash = t if clash is None else min(clash, t)
          break
        t += period * 60
    if clash is None:
      return
    wake = clash + 90
    log(f"waiting {int(wake - now)}s: a scheduled job's minute falls inside the next run")
    time.sleep(max(1, wake - now))


def past_deadline(args, expected_s):
  """True when a run of expected_s seconds started now would end after --deadline (HH:MM today)."""
  if not args.deadline:
    return False
  hour, minute = (int(x) for x in args.deadline.split(":"))
  lt = time.localtime()
  limit = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, hour, minute, 0, 0, 0, -1))
  return time.time() + expected_s > limit


def one_run(args, key, prompts, label, recipe, run_index, unit, requests_f, runs_f, expected_s):
  wait_slots(args, expected_s)
  if past_deadline(args, expected_s):
    raise SystemExit(f"stopping: a {int(expected_s)}s run would end after --deadline {args.deadline}; the pass is incomplete")
  container = CONTAINER.format(recipe)
  server = server_flags(unit["server"], args.speculative)
  for flag, val in (o.split("=", 1) for l, o in (x.split(":", 1) for x in args.set) if l == label):
    if flag in server:
      server[server.index(flag) + 1] = val
    else:
      server += [flag, val]
  for _ in range(120):  # a short job ends within seconds; wait for it rather than overlap it
    found = busy(args)
    if not found:
      break
    time.sleep(1)
  if found:
    raise SystemExit(f"refusing to start: {found}")
  cmd = podman_cmd(recipe, unit, server, args.port)
  started = time.time()
  available_before = available_gib()
  with MemSampler() as mem:
    started_proc = run(cmd)
    if started_proc.returncode != 0:
      raise SystemExit("podman run failed: " + started_proc.stderr)
    try:
      load_s = wait_ready(args.port, key, container)
      log(f"run {run_index} {label} {recipe}: ready in {load_s}s")
      sent = []
      for name, prompt, max_tokens in WARMUP:
        chat(args.port, key, recipe, prompt, max_tokens)
        sent.append(None)
      for item in prompts:
        result = chat(args.port, key, recipe, item["prompt"], args.max_tokens)
        result.update({"run": run_index, "discarded": run_index == 0, "label": label, "recipe": recipe, "tag": args.tag,
                       "speculative": server[server.index("--speculative") + 1] if "--speculative" in server else "none",
                       "category": item["category"], "prompt_id": item["id"], "t": round(time.time(), 1)})
        sent.append(result)
        log(f"  {item['id']}: decode {result['decode_tok_s']} tok/s, {result['completion_tokens']} tokens")
      lines, logs = server_lines(container)
      load_line = re.search(r"event=load_completed.*?elapsed_ms=(\d+)", logs)
    finally:
      run(["podman", "rm", "-f", "-t", "10", container])
  foreign = len(lines) - len(sent)
  problems = [f"{len(lines)} server lines for {len(sent)} requests"] if foreign else []
  for index, (result, line) in enumerate(zip(sent, lines)):
    if result is not None and (line.get("generated_tokens") != result["completion_tokens"]
                               or line.get("prompt_tokens") != result["prompt_tokens"]):
      problems.append(f"request {index}: client and server token counts differ")
  valid = not problems
  for result, line in zip(sent, lines):
    if result is not None:
      result["server"] = line
      result["valid"] = valid
      requests_f.write(json.dumps(result, ensure_ascii=False) + "\n")
  requests_f.flush()
  cache_requested, cache_granted = cache_grant(logs)
  if cache_requested and cache_granted < cache_requested:
    log(f"WARNING: Gufo trimmed the RAM cache to {cache_granted >> 20} of {cache_requested >> 20} MiB (recorded)")
  record = {"run": run_index, "planned_runs": args.runs, "discarded": run_index == 0, "label": label, "recipe": recipe, "tag": args.tag, "started": started, "ended": time.time(),
            "load_ready_s": load_s, "gufo_load_ms": int(load_line.group(1)) if load_line else None,
            "image": unit["image"], "server_args": server, "speculative": server[server.index("--speculative") + 1] if "--speculative" in server else "none",
            "warmup_requests": len(WARMUP), "measured_requests": len(prompts), "server_lines": len(lines),
            "valid": valid, "problems": problems, "foreign_requests": foreign, "jobs_started_during_run": jobs_started(args, started), "min_available_gib": round(mem.low or 0, 1),
            "available_before_load_gib": round(available_before, 1),
            "cache_requested_bytes": cache_requested, "cache_granted_bytes": cache_granted}
  runs_f.write(json.dumps(record) + "\n")
  runs_f.flush()
  if problems:
    log(f"RUN INVALID: {problems}")
  return record


def main():
  parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
  parser.add_argument("--a", default="qwen4-35b-a3b-abliterated-gufo")
  parser.add_argument("--b", default="qwen4-35b-a3b-gufo")
  parser.add_argument("--serve", choices=["A", "B"],
                      help="only start that recipe's container on --port, wait until ready and exit "
                           "(for build_prompts.py's tokenizer); remove it with podman rm -f bench-ab-<recipe>")
  parser.add_argument("--prompts", help="JSON list of {id, category, prompt} (prompt_file instead of prompt reads a file)")
  parser.add_argument("--out")
  parser.add_argument("--runs", type=int, default=5, help="measured runs per recipe")
  parser.add_argument("--warmup-runs", type=int, default=1, choices=[0, 1], help="discarded full runs per recipe first (run 0)")
  parser.add_argument("--speculative", choices=["mtp", "off"], help="override the recipes' --speculative (default: keep)")
  parser.add_argument("--max-tokens", type=int, default=512)
  parser.add_argument("--port", type=int, default=11450)
  parser.add_argument("--set", action="append", default=[], metavar="LABEL:--FLAG=VALUE",
                      help="change one server flag for recipe A or B, e.g. B:--sessions=1 (a control run)")
  parser.add_argument("--tag", help="name of this pass in the report (default: the --speculative value or 'recipe')")
  parser.add_argument("--guard-unit", action="append", default=[], metavar="UNIT",
                      help="a systemd --user unit that must not run during a run (waits up to 2 min, else stops); "
                           "its starts during a run are recorded")
  parser.add_argument("--guard-file", action="append", default=[], metavar="PATH",
                      help="a file whose presence means the host is not ready (stops)")
  parser.add_argument("--avoid-slot", action="append", default=[], metavar="MINUTE/PERIOD",
                      help="a scheduled job starts at MINUTE of every PERIOD minutes (5/10); no run overlaps it")
  parser.add_argument("--min-available-gib", type=float, metavar="GIB",
                      help="free host memory (MemAvailable) needed before each load (waits up to 2 min, else stops)")
  parser.add_argument("--expected-run-s", type=float, default=300, help="first run's expected length, for --avoid-slot")
  parser.add_argument("--deadline", metavar="HH:MM", help="start no run that would end after this time today")
  args = parser.parse_args()
  if args.deadline and not re.match(r"^\d{1,2}:\d{2}$", args.deadline):
    raise SystemExit("--deadline takes HH:MM")
  if any(not re.match(r"^\d+/\d+$", x) for x in args.avoid_slot):
    raise SystemExit("--avoid-slot takes MINUTE/PERIOD, e.g. 5/10")
  args.tag = args.tag or args.speculative or "recipe"
  if any(not re.match(r"^[AB]:--[\w-]+=", x) for x in args.set):
    raise SystemExit("--set takes A:--flag=value or B:--flag=value")

  if args.serve:
    recipe = args.a if args.serve == "A" else args.b
    unit = unit_args(recipe)
    if run(["systemctl", "--user", "is-active", UNIT.format(recipe)]).stdout.strip() == "active":
      raise SystemExit(f"stop the managed {recipe} first")
    with open(KEY_FILE) as handle:
      key = handle.read().strip()
    started = run(podman_cmd(recipe, unit, unit["server"], args.port))
    if started.returncode != 0:
      raise SystemExit("podman run failed: " + started.stderr)
    log(f"{CONTAINER.format(recipe)} ready on 127.0.0.1:{args.port} in {wait_ready(args.port, key, CONTAINER.format(recipe))}s")
    return
  if not args.prompts or not args.out:
    raise SystemExit("--prompts and --out are required")
  base = os.path.dirname(os.path.abspath(args.prompts))
  with open(args.prompts) as handle:
    prompts = json.load(handle)
  for item in prompts:
    if "prompt_file" in item:
      with open(os.path.join(base, item.pop("prompt_file")), encoding="utf-8") as handle:
        item["prompt"] = handle.read()
      if "question" in item:
        item["prompt"] += "\n\n" + item.pop("question")
  with open(KEY_FILE) as handle:
    key = handle.read().strip()
  units = {"A": unit_args(args.a), "B": unit_args(args.b)}
  recipes = {"A": args.a, "B": args.b}
  running = [r for r in recipes.values()
             if run(["systemctl", "--user", "is-active", UNIT.format(r)]).stdout.strip() == "active"]
  if running:
    raise SystemExit(f"stop the managed model first ({', '.join(running)}): one model fits at a time")
  if busy(args):
    raise SystemExit(f"host not ready: {busy(args)}")
  if os.path.exists(os.path.join(args.out, "requests.jsonl")):
    raise SystemExit(f"{args.out} already holds a pass: use a new --out")
  os.makedirs(args.out, exist_ok=True)
  with open(os.path.join(args.out, "requests.jsonl"), "a") as requests_f, \
       open(os.path.join(args.out, "runs.jsonl"), "a") as runs_f:
    first = 1 - args.warmup_runs
    expected = {"A": args.expected_run_s, "B": args.expected_run_s}
    for index in range((args.runs + args.warmup_runs) * 2):
      label = "AB"[index % 2]
      record = one_run(args, key, prompts, label, recipes[label], first + index // 2, units[label], requests_f, runs_f,
                       expected[label])
      expected[label] = record["ended"] - record["started"]
  log(f"done: {args.out}")


if __name__ == "__main__":
  main()
