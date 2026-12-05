"""Build small, synthetic layouts from the shipped UI-only pixel masks."""
import unittest

from PIL import Image, ImageFilter

from tdsmacro.game_monitor import interpret
from tdsmacro.operator import REGIONS, SUPPORTED
from tdsmacro.tds_recognition import (
    CASH, HEADING, LEVEL, MAX_LABEL, PANEL_MARKER, QUOTE, references,
)
from tdsmacro.visual import Frame
from tdsmacro.wave import WAVE_COUNTER, WAVE_LABEL, wave_masks


TOWERS = ("Operator", "Shotgunner", "Commander", "DJ Booth", "Juggernaut")
WHITE = (255, 255, 255)


def draw(image, points, xy, color=WHITE):
    left, top = xy
    for x, y in points:
        image.putpixel((x+left, y+top), color)


def frame(image):
    return Frame(1, 100, image, (0, 0, *image.size))


def values(image):
    return {name: evidence.reading.value for name, evidence in interpret(frame(image)).items()}


def make_panel(tower="Operator", level="2"):
    image = Image.new("RGB", SUPPORTED.size, (145, 116, 104))
    cash_icon, numeric, heads, markers, labels = references()
    draw(image, heads[tower][0], (HEADING[0]+18, HEADING[1]+9))
    draw(image, markers["standard"][0], PANEL_MARKER[:2], (61, 181, 245))
    draw(image, labels["level"][0], (LEVEL[0]+5, LEVEL[1]+5))
    draw(image, numeric["level"][level][0], (LEVEL[0]+48, LEVEL[1]+6))
    draw(image, cash_icon, REGIONS["cash_anchor"][:2], (52, 146, 58))
    return image


def add_currency(image, text, *, price=False, color=WHITE):
    _, numeric, _, _, _ = references()
    box, field = (QUOTE, "quote") if price else (CASH, "cash")
    left, top = box[:2]
    x = left + (11 if price else 4)
    for char in text:
        glyph = numeric[field][char][0]
        offsets = {"$": 6, ",": 19} if price else {"$": 2, ",": 11}
        default = 9 if price else 3
        draw(image, glyph, (x, top+offsets.get(char, default)), color)
        x += max(px for px, _ in glyph) + 2


class TdsRecognitionTests(unittest.TestCase):
    def test_five_tower_headings_share_one_level_reader(self):
        for tower, level in zip(TOWERS, "01237"):
            with self.subTest(tower=tower):
                data = values(make_panel(tower, level))
                self.assertEqual((data["tower"], data["level"]), (tower, int(level)))

    def test_price_is_read_from_pixels_with_commas_and_affordability(self):
        for text, price, affordable in (("$2,975", 2975, True), ("$3,150", 3150, False)):
            with self.subTest(price=price):
                image = make_panel()
                add_currency(image, "$3,000")
                is_green = affordable
                image.paste((36, 128, 69) if is_green else (169,)*3, (268, 755, 280, 763))
                image.paste((28, 90, 49) if is_green else (123,)*3, (268, 809, 280, 817))
                add_currency(image, text, price=True, color=(71, 255, 15) if is_green else (255, 96, 96))
                data = values(image)
                self.assertEqual((data["level"], data["quote"], data["cash_covers_quote"]), (2, price, affordable))
                self.assertEqual(data["card"], "enabled" if affordable else "disabled")

    def test_fully_upgraded_requires_intact_label_and_card(self):
        image = make_panel("Juggernaut", "7")
        label = references()[-1]["max"][0]
        for box in ((268, 755, 280, 763), (268, 809, 280, 817)):
            image.paste((35, 110, 58), box)
        draw(image, label, (MAX_LABEL[0]+15, MAX_LABEL[1]+2))
        data = values(image)
        self.assertEqual((data["card"], data["quote"], data["cash_covers_quote"]), ("fully upgraded", None, None))
        image.paste((80, 80, 80), (123, MAX_LABEL[1], 200, MAX_LABEL[3]))
        self.assertIsNone(values(image)["card"])
        image.paste((60, 60, 60), PANEL_MARKER)
        cleared = values(image)
        self.assertTrue(all(cleared[key] is None for key in ("tower", "level", "quote", "card")))

    def test_wave_accepts_zero_and_cyan_final_and_checks_complete_alphabets(self):
        cash_icon, numeric, _, _, _ = references()
        self.assertTrue(cash_icon)
        for field in ("cash", "quote"):
            self.assertEqual(set(numeric[field]), set("0123456789$,"))
        self.assertEqual(set(numeric["level"]), set("01234567"))
        label, alphabet = wave_masks()
        self.assertEqual(set(alphabet), set("0123456789/-"))
        for text, color, expected in (("0/40", WHITE, 0), ("40/40", (9, 192, 224), 40)):
            image = Image.new("RGB", SUPPORTED.size, (175, 126, 111))
            draw(image, label, WAVE_LABEL[:2])
            glyphs = [alphabet[char][0] for char in text]
            # Use the 20-pixel reference variants for the counter's larger layout.
            for i, char in enumerate(text):
                height = 27 if char == "/" else 20
                glyphs[i] = next(shape for shape in alphabet[char] if max(y for _, y in shape)+1 == height)
            widths = [max(x for x, _ in glyph)+1 for glyph in glyphs]
            mask = Image.new("L", (WAVE_COUNTER[2]-WAVE_COUNTER[0], WAVE_COUNTER[3]-WAVE_COUNTER[1]))
            x = 85 - (sum(widths)+4*(len(text)-1))//2
            for char, glyph, width in zip(text, glyphs, widths):
                draw(mask, glyph, (x, 5 if char == "/" else 9), 255)
                x += width+4
            image.paste((40, 40, 40), WAVE_COUNTER, mask.filter(ImageFilter.MaxFilter(5)))
            image.paste(color, WAVE_COUNTER, mask)
            self.assertEqual(values(image)["wave"], expected)
