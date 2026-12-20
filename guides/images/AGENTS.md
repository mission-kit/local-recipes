# AGENTS.md: local images with a coding agent

You are a coding agent helping an operator make and edit images with a model on their own machine.
Follow this file in order. Lines marked **OPERATOR** are done by the human, never by you: ask, wait,
then verify what you can. Run the commands from the root of this repository.

## Rules

- Never approve an image yourself. Show it, say what you see wrong in it, and wait for the operator.
- Never put a draft in the product's repository. Work in a folder outside it.
- Never switch to a paid or hosted generator because the local one failed. Report the failure.
- Never stop a model you did not start, even when memory is short. Say which one is running.
- Never print or copy the API key. The command reads it from `~/.config/omarchy/agent-local/key`.
- Never expose the endpoint beyond loopback without the operator's explicit yes for that action.
- Do not make realistic images of real people, and do not imitate a brand.

## 0. Ask first

Ask the operator and write the answers down:

- What is the image for, and at what sizes and on what backgrounds will it be shown?
- Is there an existing image to change or a style to follow? Which parts must stay the same?
- Which folder, outside the product's repository, holds the drafts?

## 1. Check the machine

```sh
omarchy models status
guides/images/local_image.py selftest
guides/images/local_image.py status
```

Verify: the self-test prints `OK`, and `status` lists `flux2-klein-4b-sdcpp`. If it says
`not installed`, do step 2. If it says `does not fit now`, tell the operator which models are running and
wait.

## 2. Install the model

**OPERATOR:** approve a download of 8.3 GiB. Then run:

```sh
omarchy models use flux2-klein-4b-sdcpp
```

This also starts the model. Verify with `omarchy models status`. Ask whether to leave it running; if not,
`omarchy models stop flux2-klein-4b-sdcpp`.

## 3. Check the finishing scripts

```sh
python3 -c 'import PIL, numpy' && python3 tests/test_image_scripts.py
```

If Pillow or numpy is missing, ask before installing them, and prefer a virtual environment.

## 4. Prove it works

```sh
guides/images/local_image.py generate --prompt-file guides/images/example/lighthouse.txt \
  --out <drafts>/lighthouse.png --seed 32
```

Open the image, show it to the operator and say how long it took. `status` must show the model as it was
before.

## 5. Do the work

Copy [plan-template.md](plan-template.md) into the drafts folder, fill it in with the answers from step 0
and follow it. The reasons behind each step are in [README.md](README.md).

When the command fails:

| Exit | Meaning | Do |
|------|---------|----|
| 2 | Wrong arguments, or the output exists | Fix the call; pick a new file name |
| 3 | Not enough memory | Name the running models and wait for the operator |
| 4 | No image model installed | Go to step 2 |
| 5 | The engine or the generation failed | `omarchy models logs flux2-klein-4b-sdcpp`, then report |

## 6. Report

Tell the operator: which images were approved and where they are, which were refused and why, the prompts
and seeds (they are in the `.json` files), and whether the model is running.
