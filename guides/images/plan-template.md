# Image plan: <what>

Copy this file to the drafts folder. Steps marked **OPERATOR** wait for a person.

- **Used in:** <page, game, app>
- **Sizes and backgrounds:** <512, 64; #ffffff, #202428>
- **Must stay the same:** <parts of the existing image>
- **Drafts folder:** <outside the product's repository>

## Steps

- [ ] 1. Write one prompt per image. Say what is in it, the view, the light and the flat background
      colour. Add "no text, no letters".
- [ ] 2. **OPERATOR:** approve the prompts and how many images there will be.
- [ ] 3. Generate two or more drafts of each with different seeds. `--keep` in every call but the last.
- [ ] 4. Discard drafts with scribbled text, extra objects or a wrong count of things. Say why.
- [ ] 5. **OPERATOR:** choose one draft of each, or ask for another round.
- [ ] 6. Edit with one reference, one change per call. Crop first if the detail is small.
- [ ] 7. Paste the edit back through a tight mask. Write down the percentage that changed.
- [ ] 8. Cut out the background, if the product needs transparency.
- [ ] 9. Make the sheet at the real sizes, before and after side by side.
- [ ] 10. **OPERATOR:** approve or refuse each image on the sheet.
- [ ] 11. Copy only the approved files to the product, with their `.json` next to the originals in the
      drafts folder.
- [ ] 12. Run `local_image.py status`, and `stop` if this plan left a model running.

## Verdicts

| Image | Draft and seed | Changed | Verdict | Who and when | Note |
|-------|----------------|---------|---------|--------------|------|
|       |                |         |         |              |      |
