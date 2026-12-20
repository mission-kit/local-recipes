# AGENTS.md: choosing a recipe

You are a coding agent helping an operator set up a local model recipe from this repository. Choose
the recipe here, then follow only that recipe's guide. You do not need to read the others.

## 1. Choose

| The operator wants | Follow |
|--------------------|--------|
| A local model for coding or chat, or mentions a context window | [guides/coding-model/AGENTS.md](guides/coding-model/AGENTS.md) |
| To make or edit images | [guides/images/AGENTS.md](guides/images/AGENTS.md) |

If the request already names one of these, go straight to its guide. Otherwise ask which one, and
wait for the answer.

## 2. Rules for every recipe

- Lines marked **OPERATOR** are done by the human, never by you: ask, wait, then verify what you can.
- Never write the API key into this repository, a log or chat. It lives in
  `~/.config/omarchy/agent-local/key` and the tooling reads it from there.
- Never expose an endpoint beyond loopback without the operator's explicit yes for that action.
- Never stop or replace another running model without saying so.
- Run the commands from the root of this repository.
