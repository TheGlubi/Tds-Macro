from dataclasses import replace
import json
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from PIL import Image, ImageDraw

from tdsmacro.operator import (
    ANNOTATION, REGIONS, SUPPORTED, CaptureViewport, glyph_spans, ink_points,
    inspect_file, inspect_operator, load_viewport, quote_ink, read_number, reference_masks,
)
from tdsmacro.visual import Frame


EXPECTED = {
    "01-empty": (None,None,720,None,None,None),
    "02-preview": (None,None,720,None,None,None),
    "03-level-0": ("Operator",0,420,325,"enabled",True),
    "04-level-1": ("Operator",1,95,700,"disabled",False),
    "o5-level-2": ("Operator",2,578,1250,"disabled",False),
}
FIELDS = ("operator","level","cash","quote","card","cash_covers_quote")


def value(result, key):
    return result.fields[key].reading.value


def read_frame(image, viewport=None):
    return inspect_operator(Frame(22,100,image,(0,0,*image.size)),viewport or CaptureViewport(SUPPORTED,SUPPORTED))


class SyntheticGlyphTests(unittest.TestCase):
    def assembled(self, field, content):
        image = Image.new("RGB",SUPPORTED.size,(175,126,111))
        _, glyphs = reference_masks()
        x = {"cash":1537,"quote":112,"level":80}[field]
        y = {"cash":1369,"quote":795,"level":681}[field]
        color = (255,96,96) if field == "quote" else (255,255,255)
        for char in content:
            bitmap = glyphs[field][char][0]
            baseline = (5 if char == "," else 0)
            for gx,gy in bitmap:
                image.putpixel((x+gx,y+gy+baseline),color)
            x += max(gx for gx,_ in bitmap)+2
        return image,glyphs

    def test_novel_currency_composed_from_known_glyphs(self):
        for field, text, amount in (("cash","$752",752),("quote","$1,375",1375)):
            with self.subTest(field=field):
                image,glyphs = self.assembled(field,text)
                self.assertEqual(read_number(image,field,glyphs)[0],amount)

    def test_missing_currency_and_invalid_comma_are_unknown(self):
        for text in ("$", "$12,50", "$03", "$1,25", "$1000"):
            with self.subTest(text=text):
                image,glyphs = self.assembled("quote",text)
                self.assertIsNone(read_number(image,"quote",glyphs)[0])

    def test_clipped_and_unrecognized_glyph_are_unknown(self):
        image,glyphs = self.assembled("quote","$325")
        draw = ImageDraw.Draw(image)
        draw.rectangle((153,795,162,804),fill=(175,126,111))
        self.assertIsNone(read_number(image,"quote",glyphs)[0])
        image,glyphs = self.assembled("cash","$720")
        draw = ImageDraw.Draw(image)
        draw.rectangle((1548,1369,1550,1381),fill=(255,255,255))
        self.assertIsNone(read_number(image,"cash",glyphs)[0])

    def test_incompatible_capture_metadata_rejects_fields(self):
        for changed in ({"size":(1920,1080)},{"dpi":120},{"language":"de"},
                        {"ui_scale_percent":125},{"mode":"windowed"}):
            with self.subTest(changed=changed):
                viewport = replace(SUPPORTED,**changed)
                result = read_frame(Image.new("RGB",SUPPORTED.size),CaptureViewport(viewport,viewport))
                self.assertIsNotNone(result.rejection)
                self.assertTrue(all(item.reading.value is None for item in result.fields.values()))


class OriginalOperatorCaptures(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path = os.environ.get("TDS_OPERATOR_FIXTURES")
        if not path:
            raise unittest.SkipTest("Set TDS_OPERATOR_FIXTURES to the local original capture directory.")
        cls.root = Path(path)
        for name in EXPECTED:
            if not (cls.root/name/"client.png").is_file() or not (cls.root/name/"capture.json").is_file():
                raise AssertionError(f"Configured original fixture is missing: {name}")

    def load(self, name):
        with Image.open(self.root/name/"client.png") as image:
            return image.convert("RGB")

    def test_all_five_originals_no_dispatch_or_instance_binding(self):
        with patch("tdsmacro.desktop.InputArbiter.send") as dispatch:
            for name, expected in reversed(tuple(EXPECTED.items())):
                with self.subTest(name=name):
                    result = inspect_file(self.root/name/"client.png")
                    self.assertEqual(tuple(value(result,key) for key in FIELDS),expected)
                    self.assertEqual(result.viewport.declared.mode,"windowed")
                    self.assertEqual(result.viewport.effective.mode,"fullscreen")
                    self.assertFalse(result.as_dict()["dispatch_allowed"])
                    self.assertEqual(set(result.fields),set(FIELDS))
            dispatch.assert_not_called()

    def test_rename_and_nonessential_metadata_removal_preserve_values(self):
        original = self.root/"o5-level-2"
        with TemporaryDirectory() as temp:
            image = Path(temp)/"arbitrary-name.png"
            manifest = Path(temp)/"arbitrary-meta.json"
            shutil.copyfile(original/"client.png",image)
            metadata = json.loads((original/"capture.json").read_text())
            manifest.write_text(json.dumps({key:metadata[key] for key in ("viewport","client_rect")}))
            result = inspect_file(image,manifest)
            self.assertEqual(tuple(value(result,key) for key in FIELDS),EXPECTED["o5-level-2"])

    def test_mode_correction_does_not_apply_to_unlisted_pixels(self):
        root = self.root/"03-level-0"
        self.assertIsNotNone(inspect_file(root/"client.png",annotation_path=None).rejection)
        with TemporaryDirectory() as temp:
            changed = Path(temp)/"changed.png"
            original = self.load("03-level-0")
            original.putpixel((0,0),(1,2,3))
            original.save(changed)
            viewport = load_viewport(changed,root/"capture.json",ANNOTATION)
            self.assertEqual(viewport.effective.mode,"windowed")

    def test_occluded_fields_do_not_leak_or_depend_on_level(self):
        original = self.load("03-level-0")
        self.assertEqual(value(read_frame(original),"quote"),325)
        scenarios = {
            "heading":("operator","level","quote"),
            "level":("level",),
            "quote":("quote","cash_covers_quote"),
            "cash":("cash","cash_covers_quote"),
            "card_top":("card",),
        }
        for region, unknown in scenarios.items():
            with self.subTest(region=region):
                covered = original.copy()
                ImageDraw.Draw(covered).rectangle(REGIONS[region],fill="black")
                result = read_frame(covered)
                for key in unknown:
                    self.assertIsNone(value(result,key),key)
                if region == "level":
                    self.assertEqual(value(result,"quote"),325)
                if region == "card_top":
                    self.assertIs(value(result,"cash_covers_quote"),True)
        blank = read_frame(Image.new("RGB",SUPPORTED.size))
        self.assertTrue(all(item.reading.value is None for item in blank.fields.values()))

    def test_cost_row_does_not_substitute_for_quote_and_partial_fill_is_rejected(self):
        original = self.load("o5-level-2")
        self.assertEqual(value(read_frame(original),"quote"),1250)
        quote_box = REGIONS["quote"]
        missing = original.copy()
        ImageDraw.Draw(missing).rectangle(quote_box,fill=(125,125,125))
        result = read_frame(missing)
        self.assertEqual(value(result,"level"),2)
        self.assertEqual(value(result,"cash"),578)
        self.assertIsNone(value(result,"quote"))
        # Mask just the final colored glyph. Leave its outline as contradictory evidence.
        clipped = original.copy()
        pixels = clipped.load()
        spans = list(glyph_spans(ink_points(original.crop(quote_box),quote_ink)))
        for x,y in spans[-1][2]:
            pixels[x+quote_box[0],y+quote_box[1]] = (125,125,125)
        self.assertIsNone(value(read_frame(clipped),"quote"))
