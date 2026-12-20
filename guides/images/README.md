# Local images: FLUX.2 [klein] 4B

Make and edit images on your own machine, and have a person approve each one before it enters a
product. Nothing is sent to a paid service and no image leaves the machine.

The model is already in the [omarchy-local-ai](https://github.com/omacom/omarchy-local-ai) catalog, so
this guide adds no catalog file. It adds what comes around the model: a command that is safe for an
agent to run, four finishing scripts and a way of working.

![The example in four steps: the original, the model's edit, the edit pasted back through a mask, and the cutout, each at three sizes on a light and a dark background](example/steps.webp)

The second column is what the model returned: the lamp is lit, but the roof, the gallery and the
background changed too. The third keeps the lit glass and nothing else: 0.66% of the pixels differ from
the original. [How it was made](example/README.md).

## Install with your agent

Paste this into a coding agent (Claude Code, Cursor, Codex) opened on the target machine:

```text
Install the local images recipe from https://github.com/mission-kit/local-recipes. Clone it, read
guides/images/AGENTS.md and follow it step by step. Stop for me at every step marked OPERATOR.
```

## Install by hand

```sh
omarchy models use flux2-klein-4b-sdcpp        # downloads 8.3 GiB, then starts the model
guides/images/local_image.py selftest
guides/images/local_image.py status
```

The command needs Python 3 and nothing else. The finishing scripts also need Pillow and numpy.

## Make an image

```sh
guides/images/local_image.py generate --prompt-file prompt.txt --out work/lighthouse.png --size 1024x1024
guides/images/local_image.py generate --prompt-file edit.txt --ref work/lighthouse.png --out work/lit.png
```

- The command starts the model, makes the image and stops the model, if it was the one that started it.
  In a batch, pass `--keep` in every call but the last. If a batch breaks halfway, run `stop`.
- Call the references `image 1`, `image 2` in the prompt, in the order of the `--ref` options.
- The same prompt, size and seed gave the same file, byte for byte, when repeated on the test machine. Next to each PNG there is
  a `.json` with the prompt, seed, model, time and sha256.
- Keep drafts outside the product's repository. Only an approved image goes in.

Exit status: `2` usage, `3` not enough memory (it names the running models and stops none of them), `4`
no model installed, `5` the engine or the generation failed.

## The way of working

1. **Generate** two or more drafts with different seeds. Ask for a flat background in a strong colour the
   object does not have; it makes the cutout possible.
2. **Edit with one reference.** Describe what stays and the one thing that changes. For a small detail,
   `scripts/crop.py` cuts the area and enlarges it to a size the model handles well.
3. **Paste back through a mask** with `scripts/paste.py`. The model redraws the whole image, so the
   colours shift everywhere. The mask keeps the original's exact pixels outside the polygon and reports how
   much changed. Draw the polygon tight: what is inside it and changed comes along, glow included.
4. **Cut out** the background with `scripts/cutout.py`.
5. **Look at the real size** with `scripts/sheet.py`: before and after, at the sizes and on the
   backgrounds the product uses.
6. **A person approves, or not.** Nothing enters the product before that. The agent does not approve its
   own image.

Each script explains its options with `--help`, writes a `.json` next to its output and never overwrites
a file. To run this as a plan with an agent, start from [plan-template.md](plan-template.md).

## Measured numbers

Measured on 2026-12-20 on one machine: AMD Ryzen AI Max+ 395, Radeon 8060S, 64 GB. Images of 1024x1024,
time of the request without the model's start. Other machines were not tested with this recipe.

| Work | Time | Images |
|------|------|--------|
| New image, no reference | 12.4 to 17.0 s | 5 |
| Edit, 1 reference | 27.8 s (median) | 64 |
| Edit, 2 references | 53.2 s (median) | 18 |

From the omarchy-local-ai catalog, not measured here: 12 GiB of RAM at the peak and 8.3 GiB of download.
The command asks for those 12 GiB plus 8 GiB free for the rest of the machine (`LOCAL_IMAGE_FLOOR_GIB`).

## Limits

- The model cannot write a transparent background. Asked for a flat one, it may still add a gradient, a
  shadow or a floor. `cutout.py` warns when the border is not flat.
- A background close to the object's colour ruins the cutout: in a test with light grey, it removed part
  of a white tower.
- Scribbles that look like text can appear on signs, screens and papers.
- With two references, objects from the second can leak into the scene. With one, the result follows it
  more closely.
- The memory check covers RAM. On a graphics card with its own memory, the engine checks that part when
  the model starts.
- Two different tools that use the same model do not share this command's queue.

## Licenses

The model and the files the catalog downloads are published under Apache 2.0 (read at the source on
2026-12-20):

- [black-forest-labs/FLUX.2-klein-4B](https://huggingface.co/black-forest-labs/FLUX.2-klein-4B), the model
- [leejet/FLUX.2-klein-4B-GGUF](https://huggingface.co/leejet/FLUX.2-klein-4B-GGUF), its weights
- [unsloth/Qwen3-4B-GGUF](https://huggingface.co/unsloth/Qwen3-4B-GGUF), the text encoder
- [Comfy-Org/flux2-klein-4B](https://huggingface.co/Comfy-Org/flux2-klein-4B), the autoencoder

The weights stay at their source. You answer for what you generate: do not imitate a real person, a brand
or another artist's work without the right to do it.
