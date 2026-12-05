from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from PIL import Image

from weekly_ig.carousel import SIZE, render_carousels
from weekly_ig.model import read_json


class CarouselTest(unittest.TestCase):
    def setUp(self):
        example = Path(__file__).resolve().parents[1] / "examples" / "live" / "edition.json"
        self.edition = read_json(example)

    def test_reviewed_live_example_renders_four_portrait_pngs(self):
        with TemporaryDirectory() as temporary:
            output = Path(temporary)
            paths = render_carousels(self.edition, output)
            self.assertEqual([path.name for path in paths],
                             ["slide-01.png", "slide-02.png", "slide-03.png", "slide-04.png"])
            for path in paths:
                with Image.open(path) as slide:
                    self.assertEqual(slide.format, "PNG")
                    self.assertEqual(slide.size, SIZE)
                    slide.verify()

    def test_held_draft_never_produces_images(self):
        edition = {"as_of": self.edition["as_of"], "posts": [
            {"status": "held", "post": self.edition["post"]},
        ]}
        with TemporaryDirectory() as temporary:
            output = Path(temporary)
            self.assertEqual(render_carousels(edition, output), [])
            self.assertEqual(list(output.iterdir()), [])

    def test_oversize_copy_fails_without_leaving_a_partial_carousel(self):
        self.edition["post"]["slides"][-1]["body"] = "Kelayakan pembiayaan " * 300
        with TemporaryDirectory() as temporary:
            output = Path(temporary)
            with self.assertRaisesRegex(ValueError, "slide 4: Slide copy does not fit"):
                render_carousels(self.edition, output)
            self.assertEqual(list(output.iterdir()), [])
