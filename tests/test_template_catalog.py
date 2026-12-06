"""在应用的模板引擎中加载整套标注和裁图，检查缩放后的匹配区域。"""

import json
import re
import unittest
from pathlib import Path

from tests._support import requires_ok


@requires_ok
class TemplateCatalogTest(unittest.TestCase):
    def test_load_all_templates_at_supported_resolutions(self):
        import numpy as np
        from ok.feature.FeatureSet import FeatureSet

        assets = Path(__file__).resolve().parents[1] / "assets"
        coco = assets / "coco_annotations.json"
        folder = assets / "templates"
        expected = {row["name"] for row in json.loads(coco.read_text(encoding="utf-8"))["categories"]}
        for path in folder.glob("*.png"):
            crop = re.fullmatch(r"(.+)_\d+x\d+_\d+_\d+", path.stem)
            self.assertIsNotNone(crop, path.name)
            expected.add(crop[1])
        for width, height in ((1280, 720), (1600, 900), (1920, 1080), (2560, 1440)):
            engine = FeatureSet(False, str(coco), 0.002, 0.002, template_folder=str(folder))
            engine.check_size(np.zeros((height, width, 3), dtype=np.uint8))
            self.assertTrue(engine.process_data())
            self.assertTrue(expected.issubset(engine.feature_dict))
            for name in expected:
                with self.subTest(name=name, width=width, height=height):
                    box = engine.box_dict[name]
                    self.assertEqual(engine.feature_dict[name].mat.shape[:2], (box.height, box.width))
                    self.assertTrue(0 <= box.x < box.x + box.width <= width)
                    self.assertTrue(0 <= box.y < box.y + box.height <= height)
