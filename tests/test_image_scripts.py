"""Tests for guides/images/scripts on small synthetic images. Needs Pillow and numpy; no model."""

import json
import pathlib
import subprocess
import sys
import tempfile
import unittest

import numpy as np
from PIL import Image, ImageDraw

SCRIPTS = pathlib.Path(__file__).resolve().parent.parent / "guides/images/scripts"


class Scripts(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = pathlib.Path(tmp.name)

    def run_script(self, name, *args, code=0):
        r = subprocess.run([sys.executable, SCRIPTS / f"{name}.py", *map(str, args)],
                           capture_output=True, text=True, cwd=self.dir)
        self.assertEqual(r.returncode, code, r.stderr)
        self.stderr = r.stderr
        return json.loads(r.stdout) if r.stdout.startswith("{") else r.stderr

    def noise(self, name, size=(160, 120), seed=1):
        a = np.random.default_rng(seed).integers(60, 180, (size[1], size[0], 3)).astype("uint8")
        Image.fromarray(a).save(self.dir / name)
        return a

    def read(self, name):
        return np.asarray(Image.open(self.dir / name))

    def test_paste_keeps_every_pixel_outside_the_polygon(self):
        before = self.noise("a.png")
        edited = np.clip(before.astype(int) + 8, 0, 255)  # the drift a model leaves everywhere
        edited[30:70, 40:90] = (250, 200, 20)
        edited[90:110, 100:150] = (0, 0, 255)  # an unwanted change outside the polygon
        Image.fromarray(edited.astype("uint8")).save(self.dir / "b.png")
        facts = self.run_script("paste", "a.png", "b.png", "o.png", "--polygon", "30,20", "100,20", "100,80", "30,80")
        out = self.read("o.png")
        outside = np.ones(before.shape[:2], bool)
        outside[20:81, 30:101] = False
        self.assertTrue((out[outside] == before[outside]).all())
        self.assertTrue((np.abs(out[40:60, 55:75].astype(int) - (250, 200, 20)) <= 1).all())
        changed = (out != before).any(-1)
        self.assertAlmostEqual(facts["changed_percent"], 100 * changed.mean(), places=2)
        self.assertGreaterEqual(facts["changed_bounds"][0], 30)

    def test_paste_of_an_unchanged_edit_changes_nothing(self):
        before = self.noise("a.png")
        Image.fromarray((before + 5).astype("uint8")).save(self.dir / "b.png")
        facts = self.run_script("paste", "a.png", "b.png", "o.png")
        self.assertEqual((facts["changed_percent"], facts["changed_bounds"]), (0.0, None))
        self.assertTrue((self.read("o.png") == before).all())

    def test_crop_then_paste_lands_in_the_same_place(self):
        Image.new("RGB", (200, 100), (120, 120, 120)).save(self.dir / "a.png")
        self.run_script("crop", "a.png", "c.png", "--box", "40,20,64,64", "--size", "256x256")
        crop = Image.open(self.dir / "c.png")
        self.assertEqual(crop.size, (256, 256))
        ImageDraw.Draw(crop).rectangle((96, 96, 159, 159), fill=(255, 0, 0))  # 16x16 at 64,44
        crop.save(self.dir / "e.png")
        self.run_script("paste", "a.png", "e.png", "o.png", "--box", "40,20,64,64", "--feather", "2")
        out = self.read("o.png")
        self.assertTrue((out[48:56, 68:76] == (255, 0, 0)).all())
        red = (out[..., 0] > 200) & (out[..., 1] < 60)
        ys, xs = np.nonzero(red)
        self.assertEqual((round(xs.mean()), round(ys.mean())), (72, 52))
        self.assertTrue((out[:, :40] == 120).all() and (out[:, 104:] == 120).all())

    def test_crop_refuses_a_stretched_size_and_a_box_outside(self):
        self.noise("a.png")
        self.assertIn("another shape", self.run_script("crop", "a.png", "c.png", "--box", "0,0,64,32",
                                                       "--size", "256x256", code=2))
        self.assertIn("does not fit", self.run_script("crop", "a.png", "c.png", "--box", "150,0,64,32", code=2))

    def test_cutout_removes_the_border_background_only(self):
        im = Image.new("RGB", (120, 120), (230, 230, 230))
        draw = ImageDraw.Draw(im)
        draw.rectangle((30, 30, 89, 89), fill=(20, 60, 160))
        draw.rectangle((50, 50, 69, 69), fill=(230, 230, 230))  # same colour as the background, enclosed
        im.save(self.dir / "a.png")
        self.run_script("cutout", "a.png", "o.png")
        alpha = self.read("o.png")[..., 3]
        self.assertEqual((alpha[5, 5], alpha[40, 40], alpha[60, 60]), (0, 255, 255))
        self.assertEqual(int((alpha == 0).sum()), 120 * 120 - 60 * 60)
        self.run_script("cutout", "a.png", "h.png", "--holes", "100")
        self.assertEqual(self.read("h.png")[60, 60, 3], 0)

    def test_cutout_takes_the_background_out_of_a_soft_edge(self):
        big = Image.new("RGB", (480, 480), (255, 255, 255))
        ImageDraw.Draw(big).ellipse((120, 120, 360, 360), fill=(200, 0, 0))
        big.resize((120, 120), Image.BOX).save(self.dir / "a.png")
        self.run_script("cutout", "a.png", "o.png", "--high", "320")
        out = self.read("o.png").astype(int)
        half = (out[..., 3] > 60) & (out[..., 3] < 200)
        self.assertTrue(half.any())
        self.assertLess(out[half][:, 1].max(), 60)  # no white left in the red edge

    def test_cutout_follows_a_winding_background(self):
        a = np.full((90, 90, 3), 20, "uint8")
        a[0] = a[:, 0] = a[-1] = a[:, -1] = 230
        for i in range(4, 86, 4):  # a corridor that turns at every row
            a[i, 2:88] = 230
            a[i:i + 4, 87 if (i // 4) % 2 else 2] = 230
        a[4, :3] = 230
        Image.fromarray(a).save(self.dir / "a.png")
        self.run_script("cutout", "a.png", "o.png", "--background", "230,230,230")
        self.assertTrue((self.read("o.png")[..., 3][a[..., 0] == 230] == 0).all())

    def test_cutout_warns_when_the_border_is_not_flat(self):
        self.noise("a.png")
        self.assertLess(self.run_script("cutout", "a.png", "o.png")["flat_border_percent"], 95)
        self.assertIn("not flat", self.stderr)

    def test_sheet_shows_every_image_at_every_size(self):
        self.noise("a.png", (100, 50))
        Image.new("RGBA", (100, 100), (0, 0, 0, 0)).save(self.dir / "clear.png")
        self.run_script("sheet", "s.png", "a.png", "clear.png", "--sizes", "64,16", "--backgrounds", "ff0000")
        out = self.read("s.png")
        self.assertEqual(out.shape[1], 16 + 2 * (64 + 16))
        self.assertTrue((out[40:60, 100:150] == (255, 0, 0)).all())  # transparent shows the background

    def test_nothing_is_overwritten_and_the_note_names_no_directory(self):
        self.noise("a.png")
        self.run_script("crop", self.dir / "a.png", self.dir / "o.png", "--box", "0,0,16,16")
        note = (self.dir / "o.json").read_text()
        self.assertNotIn(str(self.dir), note)
        self.assertEqual(json.loads(note)["sources"][0]["file"], "a.png")
        first = (self.dir / "o.png").read_bytes()
        self.assertIn("not overwritten", self.run_script("crop", "a.png", "o.png", "--box", "8,8,16,16", code=1))
        self.assertEqual((self.dir / "o.png").read_bytes(), first)


if __name__ == "__main__":
    unittest.main()
