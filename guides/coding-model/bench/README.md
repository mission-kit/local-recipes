# A/B decode benchmark

Compares two Gufo recipes on one machine: A = `qwen4-35b-a3b-abliterated-gufo`, B = `qwen4-35b-a3b-gufo`
by default. It implements the method agreed in [issue 2](https://github.com/mission-kit/local-recipes/issues/2).

- `ab_bench.py` runs one pass. Each run starts one recipe in a throwaway container with the arguments of
  its managed omarchy-local-ai unit; only `--speculative`, or one flag given with `--set`, changes.
  Run 0 of each recipe is a discarded warm-up. After it come `--runs` measured runs per recipe,
  alternating A, B, A, B, and every load also sends two discarded warm-up requests. For each request
  it records the client timings (as upstream `tools/bench` measures them: temperature 0, thinking off,
  512 tokens out, streamed) and Gufo's own line for it: generated tokens, cached prompt tokens, and
  MTP drafts proposed, accepted and rounds.
- `summarize.py` reads one or more passes and writes `summary.md`, `summary.json` and `raw.csv` (raw
  values without the model's text) into the first pass's folder.
- `issue-2/` holds the 15 prompts from issue 2 (`prompts-spec.json`, copied verbatim from the comment)
  and `build_prompts.py`, which turns them into `ab_bench.py`'s `prompts.json`.

## Before a pass

- Both recipes are set up (`omarchy models use <recipe>` once each), so their managed units exist.
- No managed instance of either recipe is running: the two do not fit in a 64 GB host's memory
  together, and the harness refuses to start while one is up. Note what was running and start it again
  afterwards.
- The machine has no other GPU work scheduled for the length of the pass. Host jobs that must not run
  during a run go in `--guard-unit` (systemd `--user` units) and `--guard-file` (marker files).
  `--avoid-slot M/P` delays a run that would overlap minute M of every P minutes, and `--deadline
  HH:MM` starts no run that would end after that time.
- There is enough free memory for both recipes to get the 4 GiB RAM prompt cache they ask for.
  `--min-available-gib` checks it before every load. On the 64 GB Strix Halo use 50 (estimated from Gufo's load
  log): with 44 to 46 GiB available, Gufo gave the official recipe 0 to 0.6 GiB of cache, and refused to load it in one of four
  measured loads. The abliterated recipe got its 4 GiB each time, because it keeps one session.

## Build the issue 2 prompts

The long prompts need the model's tokenizer, so one of the two recipes serves on 127.0.0.1:11450
while the build runs (both share the Qwen4 tokenizer). The build itself takes seconds:

```sh
B=guides/coding-model/bench
python3 $B/ab_bench.py --serve A                     # starts the container, waits until ready, exits
python3 $B/issue-2/build_prompts.py --texts <cache dir for pgNNNN.txt> --out <dir>
podman rm -f bench-ab-qwen4-35b-a3b-abliterated-gufo
```

It writes `<dir>/prompts.json` and `<dir>/manifest.json`, with the tokens kept, the prompt tokens and
the sha256 of each prompt. Each long text keeps exactly 31,500 tokens.

## Run

```sh
B=guides/coding-model/bench
python3 $B/ab_bench.py --prompts <dir>/prompts.json --out <data>/mtp --tag mtp [guards]
python3 $B/ab_bench.py --prompts <dir>/prompts.json --out <data>/off --speculative off --tag off [guards]
python3 $B/summarize.py <data>/mtp <data>/off
```

Each `--out` must be a new folder. On a Strix Halo, one run with the issue 2 prompts and MTP takes about
2.5 min (measured), so a pass of 5 runs takes about 30 min plus any waits for `--avoid-slot`. Without
speculation, expect about 50 min (estimated from a smoke test). A control pass
`--set B:--sessions=1 --tag "mtp, B --sessions 1"` runs B with A's session count. On a 64 GB host the
official recipe uses `--sessions 2` and the abliterated one `--sessions 1`.

## Reading the output

- A run is invalid, and left out of the summary, when the client's and the server's token counts
  disagree or the server served requests the harness did not send.
- `summary.md` starts with "NOT A FULL COMPARISON" when a pass is missing or stopped early, or when Gufo
  trimmed a recipe's RAM cache in a measured run. Do not compare the recipes from such a summary.
- Prefill and first-token figures use only requests with no cached prompt tokens; the summary says how
  many were left out.
- `summary.md` says whether each prompt got the same text in every run. If it did, the SD across runs is
  machine noise. If not, the SD also holds the change of text, because MTP speed depends on the text. The
  per-prompt table shows how the speed changes from one prompt to another.
- `output_sha256` shows whether A and B wrote the same text, and whether speculation changed it (it
  should not).
