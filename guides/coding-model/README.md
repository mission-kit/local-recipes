# Coding model: Qwen4 35B-A3B abliterated

Run `Qwen4 35B-A3B abliterated` (quant UD-Q4_K_XL) on your own AMD Strix Halo machine through the
Gufo engine. The model answers the questions hosted models decline. This guide covers the catalog
recipe and the measured numbers; the weights stay at their source
([SC117, apache-2.0](https://huggingface.co/SC117/Qwen4-35B-A3B-abliterated-UD-GGUF)).

The numbers below were measured on one machine: AMD Ryzen AI Max+ 395, Radeon 8060S, 64 GB.

## Install with your agent

Paste this into a coding agent (Claude Code, Cursor, Codex) opened on the target machine:

```text
Install the coding model from https://github.com/mission-kit/local-recipes. Clone it, read
guides/coding-model/AGENTS.md and follow it step by step. Ask me which context window I want before
provisioning, and stop for me at every step marked OPERATOR.
```

## Install by hand

The recipe installs as a catalog overlay. `OMARCHY_LOCAL_AI_CATALOG` replaces the whole catalog, so
copy the installed one first, then add these two files to it. Run this from the repository root:

```sh
cp -a /usr/share/omarchy-local-ai "$HOME/.local/share/omarchy-local-ai-catalog"
cp recipes/qwen4-35b-a3b-abliterated-gufo.toml \
   "$HOME/.local/share/omarchy-local-ai-catalog/recipes/"
cp measurements/qwen4-35b-a3b-abliterated-gufo-strix-halo.toml \
   "$HOME/.local/share/omarchy-local-ai-catalog/measurements/"
mkdir -p ~/.config/environment.d
echo "OMARCHY_LOCAL_AI_CATALOG=$HOME/.local/share/omarchy-local-ai-catalog" \
  > ~/.config/environment.d/91-local-recipes.conf   # re-login after this
omarchy models use qwen4-35b-a3b-abliterated-gufo
omarchy models status
```

## Which quant Gufo accepts

Gufo's qwen4exp provider validates the GGUF's tensors, not just `general.architecture`. The Dynamic
**UD-Q4_K_XL** layout loads. The orcarouter **Mix-33G** mixed-quant build of the same abliterated
model is rejected at load with `No text provider found for model architecture`. This recipe uses the
SC117 UD-Q4_K_XL rebuild (base model `unsloth/Qwen4-35B-A3B-GGUF`), which keeps the layout and the
embedded MTP head the provider expects. If you swap weights, check the quantization first.

## Memory budget

One model runs at a time: memory admission allows only one. Peaks measured on a 64 GB Strix Halo with
the desktop up (`--speculative mtp --sessions 1`):

| Variant  | Context | RAM peak | GTT peak |
|----------|---------|----------|----------|
| Full     | 262144  | 51 GiB   | 40 GiB   |
| Small    | 131072  | 46 GiB   | 36 GiB   |

On a 60 GiB host with the desktop up (~51 GiB free), the full window sits right at the edge: free
RAM, or use the small variant.

## Measured numbers

`tools/bench` from the upstream repo (a short prompt, a ~32K-token prompt, a code edit; temperature
0, thinking off, 512 tokens out, streamed), on the machine declared in
[`measurements/`](../../measurements/), next to the official `qwen4-35b-a3b-gufo` recipe on the same
machine:

| Metric                     | This recipe | Official recipe |
|----------------------------|-------------|-----------------|
| load                       | 14.1 s      | 13.5 s          |
| short: decode              | 111.3 tok/s | 98.6 tok/s      |
| long (~31.7K): prefill     | 2944.2 tok/s| 2912.2 tok/s    |
| long: decode               | 105.3 tok/s | 119.2 tok/s     |
| edit: decode               | 279.1 tok/s | 213.3 tok/s     |

Same machine, same method: similar prefill; decode differs by prompt, cause not yet measured.

## Manual probe

The managed service binds to loopback only. A manual `podman run` needs the two options the managed
quadlet provides: `--device /dev/kfd` and `--ulimit memlock=-1:-1`. Without them the load fails with
`weight upload staging allocation failed` even with plenty of free memory. Details in
[docs/manual-probe.md](../../docs/manual-probe.md).

## Endpoint

The recipe configures a service that listens on `127.0.0.1` only. Exposing it is a separate act:
`omarchy models share` or a reverse proxy of your own.
