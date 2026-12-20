# Security

## Model

- The model service listens on `127.0.0.1` only. The API key lives in
  `~/.config/omarchy/agent-local/key` (`chmod 600`, outside any repo). Publishing this recipe
  exposes configuration, never the endpoint; exposing the endpoint is a separate, deliberate act.
- Weights are downloaded from Hugging Face at a pinned revision and are the only third-party input.
  The abliterated coding model answers prompts it would otherwise refuse; treat its output as untrusted
  input to whatever you build on it, like any model output.
- The runtime runs in the same user session as your desktop. It is a service, not a sandbox.

## Reporting

Please report a vulnerability privately through GitHub's "Report a vulnerability" (Security tab of this
repo) rather than in a public issue. Do not include tokens, hostnames or other private values in reports.