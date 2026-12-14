"""Local canvas artwork stays optional and outside the distributed app."""
import base64
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from netsim.local_canvas_art import artwork,manifest,_read_pack

PNG=base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aBe0AAAAASUVORK5CYII=")

class LocalCanvasArtTests(unittest.TestCase):
    def test_optional_validated_png_only(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            (root/"router.png").write_bytes(PNG)
            (root/"not-png.png").write_text("not an image")
            (root/"invalid key.png").write_bytes(PNG)
            (root/"outside.svg").write_text("<svg/>")
            if os.name!="nt":
                (root/"alias.png").symlink_to(root/"router.png")
            with patch.dict(os.environ,{"PACKETTRACKER_CANVAS_ART":d}):
                self.assertEqual(manifest(),{"router":{"width":1,"height":1}})
                self.assertEqual(artwork("router"),PNG)
                self.assertIsNone(artwork("../router"))
                self.assertIsNone(artwork("alias"))
            with patch.dict(os.environ,{"PACKETTRACKER_CANVAS_ART":""}):
                self.assertEqual(manifest(),{})
                self.assertIsNone(artwork("router"))
        _read_pack.cache_clear()

if __name__=="__main__":unittest.main()
