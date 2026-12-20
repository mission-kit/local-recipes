# Local Recipes

**Mission Kit recipes for models that run on your own machine.** Each recipe is a guide for one job:
what it does, how much memory it needs, how to install it and what was measured. All of them use
[omarchy-local-ai](https://github.com/omacom/omarchy-local-ai) (`omarchy models`), listen on
`127.0.0.1` only and leave the model weights at their source.

## Recipes

| Recipe | What it does | Memory (RAM peak) | Tested on |
|--------|--------------|-------------------|-----------|
| [Coding model](guides/coding-model/README.md) | Serves Qwen4 35B-A3B abliterated to your coding agent | 46 to 51 GiB, by context window | Ryzen AI Max+ 395, 64 GB |
| [Local images](guides/images/README.md) | Makes and edits images, with a person approving each one | 12 GiB (catalog value) | Ryzen AI Max+ 395, 64 GB |

`omarchy models` checks free memory before it starts a model, so two large ones may not fit together.

## Install with your agent

Paste this into a coding agent (Claude Code, Cursor, Codex) opened on the target machine:

```text
Install a recipe from https://github.com/mission-kit/local-recipes. Clone it, read AGENTS.md and
follow it step by step. Ask me which recipe I want, and stop for me at every step marked OPERATOR.
```

To install by hand, open the recipe's guide in the table above.

## Layout

```text
guides/<recipe>/   README.md for people, AGENTS.md for coding agents
recipes/           catalog files for models that are not in the omarchy-local-ai catalog
measurements/      the measured numbers behind each file in recipes/
```

To add a recipe, add its folder under `guides/` and one row to the table. `bash tests/run.sh` checks
both.

## Security

See [SECURITY.md](SECURITY.md). Exposing an endpoint beyond your machine is a separate act that no
recipe does for you.
