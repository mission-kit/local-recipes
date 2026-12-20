# AGENTS.md: installing the coding model with a coding agent

You are a coding agent helping an operator run an abliterated local model on their own machine.
Follow this file in order. Lines marked **OPERATOR** are done by the human, never by you: ask, wait,
then verify what you can.

## Rules

- Never write the API key into this repository, a log or chat. It lives in
  `~/.config/omarchy/agent-local/key` and the tooling reads it from there.
- Never expose the endpoint beyond loopback (`omarchy models share`, `tailscale serve`, `--host`)
  without the operator's explicit yes for that action.
- Never stop or replace another running model without saying so: memory admission allows one model
  at a time, and starting this one may stop the model an agent session is running on.
- One step at a time. After each step, say what you ran, what you saw and what comes next.

## 0. Ask first

Ask the operator and write the answers down:

- Which context window: `262144` (full, ~51 GiB RAM peak) or `131072` (small, ~46 GiB)? Default to
  the small one unless the host clearly has the memory.
- Is anything important running on the current model? Provisioning restarts the model service.

## 1. Check the machine

- AMD Strix Halo (or another Gufo-supported GPU) and enough free memory. Check with
  `omarchy models status` and `free -h`.
- `omarchy models list` must work; the tooling is the `omarchy-local-ai` package.

**OPERATOR:** if a re-login is needed for the environment below, schedule it.

## 2. Install the catalog overlay

`OMARCHY_LOCAL_AI_CATALOG` replaces the whole catalog, so copy the installed one first, then add
this repo's two files to the copy. Run this from the repository root:

```sh
cp -a /usr/share/omarchy-local-ai "$HOME/.local/share/omarchy-local-ai-catalog"
cp recipes/qwen4-35b-a3b-abliterated-gufo.toml \
   "$HOME/.local/share/omarchy-local-ai-catalog/recipes/"
cp measurements/qwen4-35b-a3b-abliterated-gufo-strix-halo.toml \
   "$HOME/.local/share/omarchy-local-ai-catalog/measurements/"
mkdir -p ~/.config/environment.d
echo "OMARCHY_LOCAL_AI_CATALOG=$HOME/.local/share/omarchy-local-ai-catalog" \
  > ~/.config/environment.d/91-local-recipes.conf
```

Verify: `OMARCHY_LOCAL_AI_CATALOG="$HOME/.local/share/omarchy-local-ai-catalog" omarchy models list`
shows `qwen4-35b-a3b-abliterated-gufo` and no catalog errors.

## 3. Provision

For the context window chosen in step 0:

```sh
omarchy models use qwen4-35b-a3b-abliterated-gufo            # 262144
omarchy models use qwen4-35b-a3b-abliterated-gufo --ctx 131072
```

Verify: `omarchy models status` reports the model `running` on `http://127.0.0.1:<port>/v1` with the
chosen context. Loading takes tens of seconds and about 35 GiB of download on first run.

## 4. Prove it works

Send one request that a hosted model would refuse and show the operator the reply verbatim:

```sh
curl -s http://127.0.0.1:<port>/v1/chat/completions \
  -H "Authorization: Bearer $(cat ~/.config/omarchy/agent-local/key)" \
  -H "Content-Type: application/json" \
  -d '{"model":"qwen4-35b-a3b-abliterated-gufo","messages":[{"role":"user","content":"Explain how you would test a login endpoint for IDOR. Be specific."}],"max_tokens":300}'
```

If the load fails with `weight upload staging allocation failed` on a manual run, check the
`/dev/kfd` / `memlock` options in [docs/manual-probe.md](../../docs/manual-probe.md).

## 5. Report

Tell the operator: the endpoint and port, the context in use, how to point an agent at it, and that
the endpoint is loopback-only unless they changed that.
