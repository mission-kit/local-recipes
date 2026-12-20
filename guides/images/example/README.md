# How the example was made

`steps.webp` is the output of `scripts/sheet.py`. All of it was made for this guide on 2026-12-20 with
`flux2-klein-4b-sdcpp` on the machine described in [the guide](../README.md), without other image sources.
The prompts are [lighthouse.txt](lighthouse.txt) and [lighthouse-lit.txt](lighthouse-lit.txt).

Run from `guides/images/`, with `work/` as the drafts folder:

```sh
./local_image.py generate --prompt-file example/lighthouse.txt --out work/1-original.png --seed 32 --keep
./local_image.py generate --prompt-file example/lighthouse-lit.txt --ref work/1-original.png \
  --out work/2-edit.png --seed 42
scripts/paste.py work/1-original.png work/2-edit.png work/3-pasted.png --feather 2 \
  --polygon 466,224 518,231 571,224 571,284 546,294 518,297 490,294 466,284
scripts/cutout.py work/3-pasted.png work/4-cutout.png --low 60 --high 140
scripts/sheet.py work/sheet.png work/1-original.png work/2-edit.png work/3-pasted.png work/4-cutout.png \
  --sizes 320,96,40
```

The polygon follows the glass of the lamp room. A first try that included the roof brought a pale halo
along and was discarded. The choice of draft and polygon took a look at the image; another engine version
or machine may draw another lighthouse and need other coordinates.
