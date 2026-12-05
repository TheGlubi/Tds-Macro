from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from PIL import Image

from tdsmacro.game_capture import Client, capture_sample
from tdsmacro.profile import read_json


class CaptureTests(unittest.TestCase):
    def test_manifest_contains_client_geometry_and_dpi_without_window_title(self):
        with TemporaryDirectory() as temp:
            client = Client(7,42,(100,110,132,130),(0,0,1920,1080),144,"DISPLAY1",False)
            class Source:
                def foreground(self):
                    return client
            def image(bounds):
                self.assertEqual(bounds,client.rect)
                sample = Image.new("RGB",client.size)
                sample.putpixel((9,9),(200,100,0))
                return sample
            result = capture_sample(Path(temp),"upgrade-quote",mode="windowed",language="en",scale=100,
                                    source=Source(),screenshot=image)
            record = read_json(result/"capture.json")
            self.assertEqual(record["viewport"]["size"],[32,20])
            self.assertEqual(record["viewport"]["dpi"],144)
            self.assertFalse({"handle","process_id","title"} & record.keys())
            self.assertTrue((result/"client.png").is_file())

    def test_focus_change_or_blank_frame_stores_nothing(self):
        client = Client(7,42,(0,0,20,20),(0,0,1920,1080),96,"DISPLAY1",False)
        for after in (client,replace(client,handle=8)):
            with TemporaryDirectory() as temp:
                class Source:
                    frames = iter((client,after))
                    def foreground(self):
                        return next(self.frames)
                def sample(_):
                    image = Image.new("RGB",(20,20))
                    if after != client:
                        image.putpixel((5,5),(200,100,0))
                    return image
                with self.assertRaisesRegex(OSError,"blank" if after == client else "changed"):
                    capture_sample(Path(temp),"tower-selected",mode="windowed",language="en",scale=100,
                                   source=Source(),screenshot=sample)
                self.assertEqual(list(Path(temp).iterdir()),[])
