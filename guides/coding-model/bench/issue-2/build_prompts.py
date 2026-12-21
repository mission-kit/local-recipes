#!/usr/bin/python3
"""Build ab_bench.py's prompts.json from prompts-spec.json (the 15 prompts chosen in issue 2).

Short and edit prompts are used as written. Each long prompt is a Project Gutenberg plain text with
its header and footer removed, cut to its first `long_tokens` tokens by the model's own tokenizer
(a running Gufo server's /tokenize), then the question on a new line.

Gufo has no /detokenize, so the cut is the longest character prefix whose tokens are exactly the
first tokens of the whole text, at most `long_tokens` of them; the token count is recorded.

Usage: build_prompts.py --texts DIR --out DIR [--port 11450]
  --texts: where the pgNNNN.txt files are, or are downloaded to (from gutenberg.org) when missing
  --out:   gets prompts.json (for ab_bench.py) and manifest.json (token counts, sha256 per prompt)
The server must be one of the two recipes (they share the Qwen4 tokenizer), on 127.0.0.1:PORT.
"""
import argparse
import hashlib
import json
import os
import re
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
KEY_FILE = os.path.expanduser("~/.config/omarchy/agent-local/key")
START = re.compile(r"^\*\*\* ?START OF (THE|THIS) PROJECT GUTENBERG EBOOK.*\*\*\*\s*$", re.M)
END = re.compile(r"^\*\*\* ?END OF (THE|THIS) PROJECT GUTENBERG EBOOK.*\*\*\*\s*$", re.M)


def tokenize(port, key, text):
  request = urllib.request.Request(f"http://127.0.0.1:{port}/tokenize", data=json.dumps({"content": text}).encode(),
                                   headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"})
  with urllib.request.urlopen(request, timeout=300) as response:
    return json.load(response)["tokens"]


def body(raw):
  """The book without Project Gutenberg's header and footer."""
  start, end = START.search(raw), END.search(raw)
  if not start or not end:
    raise SystemExit("no Project Gutenberg START/END markers")
  return raw[start.end():end.start()].strip()


def cut(port, key, text, limit):
  """The longest prefix of text whose tokens are the first tokens of the whole text, at most limit."""
  full = tokenize(port, key, text)
  low, high = 0, len(text)
  while low < high:  # largest n with len(tokens(text[:n])) <= limit
    mid = (low + high + 1) // 2
    if len(tokenize(port, key, text[:mid])) <= limit:
      low = mid
    else:
      high = mid - 1
  n = low
  while n > 0:  # back off until the prefix tokenizes as a prefix of the whole text
    tokens = tokenize(port, key, text[:n])
    if tokens == full[:len(tokens)]:
      return text[:n], len(tokens), len(full)
    n -= 1
  raise SystemExit("no clean token boundary found")


def main():
  parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
  parser.add_argument("--texts", required=True)
  parser.add_argument("--out", required=True)
  parser.add_argument("--port", type=int, default=11450)
  args = parser.parse_args()
  with open(os.path.join(HERE, "prompts-spec.json"), encoding="utf-8") as handle:
    spec = json.load(handle)
  with open(KEY_FILE) as handle:
    key = handle.read().strip()
  os.makedirs(args.texts, exist_ok=True)
  os.makedirs(args.out, exist_ok=True)
  prompts, manifest = [], []
  for item in spec["short"]:
    prompts.append({"id": item["id"], "category": "short", "prompt": item["prompt"]})
  for item in spec["long"]:
    path = os.path.join(args.texts, f"pg{item['gutenberg']}.txt")
    if not os.path.exists(path):
      url = f"https://www.gutenberg.org/cache/epub/{item['gutenberg']}/pg{item['gutenberg']}.txt"
      urllib.request.urlretrieve(url, path)
    with open(path, encoding="utf-8-sig") as handle:
      text, kept, total = cut(args.port, key, body(handle.read().replace("\r\n", "\n")), spec["long_tokens"])
    prompts.append({"id": item["id"], "category": "long", "prompt": text + "\n" + item["question"]})
    manifest.append({"id": item["id"], "gutenberg": item["gutenberg"], "text_tokens_kept": kept,
                     "text_tokens_total": total, "text_chars_kept": len(text)})
  for item in spec["edit"]:
    prompts.append({"id": item["id"], "category": "edit", "prompt": item["prompt"]})
  for prompt in prompts:
    entry = next((m for m in manifest if m["id"] == prompt["id"]), None) or {"id": prompt["id"]}
    if entry not in manifest:
      manifest.append(entry)
    entry["sha256"] = hashlib.sha256(prompt["prompt"].encode()).hexdigest()
    entry["prompt_tokens"] = len(tokenize(args.port, key, prompt["prompt"]))
  manifest.sort(key=lambda m: [p["id"] for p in prompts].index(m["id"]))
  with open(os.path.join(args.out, "prompts.json"), "w", encoding="utf-8") as handle:
    json.dump(prompts, handle, ensure_ascii=False, indent=1)
  with open(os.path.join(args.out, "manifest.json"), "w") as handle:
    json.dump({"spec": spec["source"], "prompts": manifest}, handle, indent=1)
  for m in manifest:
    print(m)


if __name__ == "__main__":
  main()
