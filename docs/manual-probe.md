# Manual probe

The managed service is a quadlet that provides the GPU devices and memory limits itself. A manual
`podman run` against the same GGUF needs two options it normally takes for granted:

```sh
podman run --rm -it \
  --device /dev/render --device /dev/kfd \
  --ulimit memlock=-1:-1 \
  -v "$HOME/.cache/huggingface:/models:ro,Z" \
  -p 127.0.0.1:8080:8080 \
  ghcr.io/omacom/omarchy-local-ai/gufo \
  --model /models/UD-Q4_K_XL/Qwen4-35B-A3B-abliterated-UD-Q4_K_XL-00001-of-00002.gguf \
  --ctx-size 131072 --speculative mtp
```

Without `--device /dev/kfd` and `--ulimit memlock=-1:-1` the load fails with
`Failed to load Flash-Next model: weight upload staging allocation failed` even with plenty of free
memory.

Other options a manual run needs to match the managed one:

- `--speculative mtp`: the GGUF carries an embedded MTP head (block 40); without the flag the speed
  numbers in this repo do not apply.
- One session (`--sessions 1`) on 64 GB hosts: two sessions do not fit the memory budget.
- Loopback binding (`127.0.0.1`): publishing the recipe does not mean exposing the endpoint.