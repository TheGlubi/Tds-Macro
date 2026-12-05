"""Mock calibration, screenshot metadata, and deterministic pixel detectors."""
from __future__ import annotations

from dataclasses import dataclass
import time
from PIL import Image, ImageDraw, ImageFont

SIZE = (760, 500)
BG = "#101d29"
PANEL = "#1c3445"
FG = "#f1f5f7"
DIM = "#a9bebd"
AMBER = "#e6ad65"
BUTTON = "#275768"
ACTIVE = "#6fd2af"
ERROR = "#f28989"
STATES = {
    "Lobby": "#5e9af5", "SoloNavigation": "#9edcff", "MapSelection": "#913bcc",
    "VIPMapSelection": "#f1bf71", "ModeAndModifiers": "#59b6da",
    "Loading": "#e79e47", "CameraAlignment": "#74eac8",
    "MatchReady": "#a2fa8a", "InMatch": "#60c6a0", "Results": "#f9df78",
    "Reconnecting": "#d57876", "LeavingUnmanagedMatch": "#bd80cb",
}
SECONDARY = {state: color for state, color in zip(STATES, reversed(list(STATES.values())))}
MOCK_TOWER_TYPE = "Mock tower"
SLOTS = ("A", "B", "C", "D")
POSITIONS = {name: (66 + 122 * index, 207, 168 + 122 * index, 280)
             for index, name in enumerate(SLOTS)}
CONTROLS = {
    "primary": (568, 395, 728, 444), "alternate": (389, 395, 550, 444),
    "configure": (389, 326, 550, 376), "upgrade": (568, 212, 728, 246),
    "targeting": (568, 251, 728, 285), "sell": (568, 290, 728, 324),
    "call": (30, 302, 157, 343), "caravan": (166, 302, 299, 343),
    "dj": (308, 302, 438, 343), "track": (446, 302, 553, 343),
    "consumable": (30, 354, 157, 396), "skip": (166, 354, 299, 396),
    "auto_skip": (308, 354, 438, 396), "camera": (446, 354, 553, 396),
    "leave": (568, 449, 728, 482),
}
NUMBERS = {"wave": (30, 104, 2), "cash": (147, 104, 5), "enemies": (300, 104, 2),
           "guardian_hp": (415, 104, 5), "reward": (571, 104, 4),
           "level": (580, 166, 2), "stock": (38, 405, 2), "used": (96, 405, 2),
           "skipped": (178, 405, 2), "effect": (317, 445, 5),
           **{f"tower_{slot}": (89 + 122*i, 246, 2) for i, slot in enumerate(SLOTS)}}
FLAGS = {
    "map": (37, 173, {"Mock Ridge": "#61bde4", "Other": "#dc8b66"}),
    "mode": (64, 173, {"Solo": "#61bde4", "Team": "#dc8b66"}),
    "speed": (91, 173, {2: "#61bde4", 1: "#dc8b66"}),
    "modifiers": (118, 173, {"Mock set": "#61bde4", "Wrong set": "#dc8b66"}),
    "loadout": (145, 173, {"Mock set": "#61bde4", "Wrong set": "#dc8b66"}),
    "selected": (571, 168, {"A": "#f9aa6c", "B": "#6f9fcd", "C": "#cb9399", "D": "#b9be90", "None": "#536675"}),
    "selected_type": (665, 174, {MOCK_TOWER_TYPE: "#7caed9"}),
    "path": (638, 174, {"Top": "#f9aa6c", "Default": "#6f9fcd"}),
    "track": (459, 450, {"Green": "#61c7a1", "Red": "#f57c83", "Purple": "#c994e6"}),
    "targeting": (500, 450, {"First": "#61c7a1", "Last": "#f57c83"}),
    "result": (611, 151, {"Victory": "#61c7a1", "Defeat": "#f57c83"}),
    "camera": (536, 450, {"Main": "#61c7a1", "Rear": "#f57c83"}),
}
for index, name in enumerate(("ready", "call_ready", "caravan_ready", "dj_ready", "auto_skip", "guardian")):
    FLAGS[name] = (34 + index * 39, 450, {True: "#61c7a1", False: "#f57c83"})
for slot, (x, _, _, bottom) in POSITIONS.items():
    FLAGS[f"tower_present_{slot}"] = (x+83, bottom-9, {True: "#7caed9", False: "#e8c98a"})
    for index, key in enumerate(("call_ready", "caravan_ready", "dj_ready")):
        FLAGS[f"{key}_{slot}"] = (x+15+index*23, bottom-9, {True: "#61c7a1", False: "#f57c83"})

SEGMENTS = (
    (3, 1, 10, 2), (11, 3, 12, 8), (11, 10, 12, 15), (3, 16, 10, 17),
    (1, 10, 2, 15), (1, 3, 2, 8), (3, 8, 10, 9),
)
DIGITS = ("012345", "12", "01643", "01236", "1256", "05623", "056432", "012", "0123456", "012563")
GLYPHS = {"".join(sorted(code)): i for i, code in enumerate(DIGITS)}
INK = (249, 221, 164)


def rgb(color):
    return tuple(bytes.fromhex(color[1:]))


def center(box):
    return (box[0] + box[2]) // 2, (box[1] + box[3]) // 2


def paint_number(draw, key, value):
    x, y, length = NUMBERS[key]
    if value is None or value < 0 or value >= 10**length:
        return
    for offset, numeral in enumerate(f"{value:0{length}d}"):
        for segment in DIGITS[int(numeral)]:
            left, top, right, bottom = SEGMENTS[int(segment)]
            draw.rectangle((x + offset*16 + left, y+top, x + offset*16 + right, y+bottom), fill=INK)


def paint_flag(draw, name, value):
    x, y, palette = FLAGS[name]
    if value in palette:
        draw.rectangle((x-4, y-4, x+4, y+4), fill=palette[value])


def paint_control(draw, font, key, label, enabled=True):
    box = CONTROLS[key]
    draw.rounded_rectangle(box, radius=6, fill=BUTTON if enabled else PANEL)
    draw.text(center(box), label, anchor="mm", font=font, fill=FG if enabled else DIM)


@dataclass(frozen=True)
class Frame:
    id: int
    timestamp: float
    image: Image.Image
    bounds: tuple[int, int, int, int]


@dataclass(frozen=True)
class Reading:
    value: object
    frame_id: int
    timestamp: float
    region: tuple
    detector: str
    quality: float


@dataclass
class Observation:
    frame: Frame
    readings: dict[str, Reading]
    buttons: frozenset[str]

    def get(self, name):
        reading = self.readings.get(name)
        return reading.value if reading else None

    @property
    def state(self):
        return self.get("state")


def recognize(frame, now=None):
    now = time.monotonic() if now is None else now
    image = frame.image
    readings = {}
    buttons = frozenset()

    def set_reading(name, value, region, detector):
        readings[name] = Reading(value, frame.id, frame.timestamp, region, detector,
                                 float(value is not None))

    valid = image.size == SIZE and 0 <= now-frame.timestamp <= 0.35
    pixels = image.load() if valid else None
    state = None
    if pixels is not None and pixels[692, 44] == rgb(DIM) and pixels[738, 482] == rgb(DIM):
        matches = [key for key in STATES if pixels[36, 44] == rgb(STATES[key])
                   and pixels[54, 44] == rgb(SECONDARY[key])]
        state = matches[0] if len(matches) == 1 else None
    set_reading("state", state, (26, 26, 746, 492), "mock.state.v1")
    for name, (x, y, count) in NUMBERS.items():
        value = None
        if state:
            digits = []
            for offset in range(count):
                pattern = ""
                for index, (left, top, right, bottom) in enumerate(SEGMENTS):
                    if pixels[x+offset*16+(left+right)//2, y+(top+bottom)//2] == INK:
                        pattern += str(index)
                if pattern not in GLYPHS:
                    break
                digits.append(str(GLYPHS[pattern]))
            if len(digits) == count:
                value = int("".join(digits))
        set_reading(name, value, (x, y, x+count*16, y+18), "mock.glyph.v1")
    for name, (x, y, palette) in FLAGS.items():
        value = None
        if state:
            value = next((key for key, color in palette.items() if pixels[x, y] == rgb(color)), None)
        set_reading(name, value, (x-4, y-4, x+5, y+5), "mock.color.v1")
    for slot in SLOTS:
        occupying = readings[f"tower_present_{slot}"]
        set_reading(f"tower_type_{slot}", MOCK_TOWER_TYPE if occupying.value is True else None,
                    occupying.region, "mock.color.v1")
    if state:
        buttons = frozenset(name for name,(x, y, _, _) in CONTROLS.items()
                            if pixels[x+8, y+5] == rgb(BUTTON))
    return Observation(frame, readings, buttons)


@dataclass(frozen=True)
class NumberRange:
    """Inclusive bounds from a display with a verified rounding convention."""
    lower: int
    upper: int

    def __post_init__(self):
        if type(self.lower) is not int or type(self.upper) is not int or not 0 <= self.lower <= self.upper:
            raise ValueError("Invalid numeric observation bounds.")


def quantify_number(text, *, step=None):
    """Inclusive interval. Accept rounded values only with a verified step."""
    import re
    if re.fullmatch(r"(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)", text):
        exact = int(text.replace(",", ""))
        return exact, exact
    if not isinstance(step, int) or step < 1:
        return None
    match = re.fullmatch(r"([0-9]+)(?:\.([0-9]{1,3}))?([KM])", text)
    if not match:
        return None
    whole, fraction, unit = match.groups()
    multiplier = {"K": 1000, "M": 1_000_000}[unit]
    fraction = fraction or ""
    if multiplier // 10**len(fraction) != step:
        return None
    value = int(whole) * multiplier + (int(fraction or "0") * step)
    return max(0, value - step//2), value + (step-1)//2


FONT = ImageFont.load_default()
