from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from PIL import Image

from weekly_ig.carousel import SIZE, render_carousels
from weekly_ig.design import default_slides, plan_carousels
from weekly_ig.model import ModelError, read_json


class DesignModel:
    name = "test-designer"

    def __init__(self, results):
        self.results = results
        self.calls = []

    def complete(self, stage, payload):
        self.calls.append((stage, payload))
        if isinstance(self.results, ModelError):
            raise self.results
        return {"designs": self.results}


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

    def test_valid_model_layout_changes_the_render(self):
        post = self.edition["post"]
        slides = default_slides(post)
        slides[0]["anchor"] = "left"
        model = DesignModel([{"event_id": post["event_id"], "slides": slides}])
        design = plan_carousels(self.edition, model)
        self.assertEqual(design["designs"][0]["origin"], "gemini")
        self.assertEqual(model.calls[0][0], "design")
        self.assertEqual(model.calls[0][1]["posts"][0]["slides"][0]["title"], post["slides"][0]["title"])
        with TemporaryDirectory() as temporary:
            output = Path(temporary)
            original = render_carousels(self.edition, output / "fallback")
            varied = render_carousels(self.edition, output / "model", design)
            self.assertNotEqual(original[0].read_bytes(), varied[0].read_bytes())

    def test_partial_number_falls_back_without_changing_the_approved_wording(self):
        post = self.edition["post"]
        slides = default_slides(post)
        complete = slides[1]["emphasis"][0]
        slides[1]["emphasis"] = [complete.rsplit(" ", 1)[0]]
        design = plan_carousels(self.edition, DesignModel([{"event_id": post["event_id"], "slides": slides}]))
        result = design["designs"][0]
        self.assertEqual(result["origin"], "fallback")
        self.assertEqual(result["slides"][1]["emphasis"], [complete])
        self.assertIn("exact, complete figure", result["reason"])

    def test_numeric_emphasis_requires_a_compact_supporting_motif(self):
        post = self.edition["post"]
        slides = default_slides(post)
        slides[1]["scale"] = "wide"
        design = plan_carousels(self.edition, DesignModel([{"event_id": post["event_id"], "slides": slides}]))
        result = design["designs"][0]
        self.assertEqual(result["origin"], "fallback")
        self.assertEqual(result["slides"][1]["scale"], "compact")
        self.assertIn("compact supporting motif", result["reason"])

    def test_model_error_falls_back_and_held_posts_do_not_call_the_model(self):
        model = DesignModel(ModelError("Temporary design timeout"))
        design = plan_carousels(self.edition, model)
        self.assertEqual(design["designs"][0]["origin"], "fallback")
        self.assertEqual(design["designs"][0]["reason"], "Temporary design timeout")
        self.edition["state"] = "held"
        self.assertEqual(plan_carousels(self.edition, model)["designs"], [])
        self.assertEqual(len(model.calls), 1)
