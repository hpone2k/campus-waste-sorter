"""Coordinate regressions for angle retries and camera framing."""

import unittest

from PIL import Image, ImageDraw

if __package__:
    from .archived_openvocab import _angle_consensus, _original_box, category_thresholds
    from .viewpoint import close_item, context_image, unpad_box
else:
    from archived_openvocab import _angle_consensus, _original_box, category_thresholds
    from viewpoint import close_item, context_image, unpad_box


class ViewpointTests(unittest.TestCase):
    def test_box_roundtrips_for_rectangular_frames(self):
        mask = Image.new("L", (320, 240))
        ImageDraw.Draw(mask).rectangle((32, 72, 127, 167), fill=255)
        expected = [0.1, 0.3, 0.4, 0.7]

        def normalized_bounds(image):
            bounds = image.getbbox()
            return [n / scale for n, scale in zip(bounds, image.size * 2)]

        view = mask
        for quarter in range(4):
            restored = _original_box(normalized_bounds(view), quarter)
            for original, returned in zip(expected, restored):
                self.assertAlmostEqual(original, returned)
            view = view.transpose(Image.Transpose.ROTATE_90)
        padded, margin = context_image(mask, 0)
        self.assertEqual(unpad_box(normalized_bounds(padded), mask, margin), expected)

    def test_disjoint_equal_categories_remain_separate(self):
        first = {"label": "newspaper", "category": "Paper", "confidence": 0.88, "box": [0.1, 0.1, 0.3, 0.4]}
        # Converted back from a 180° view, this second box is on the right-hand side.
        second = {**first, "box": [0.1, 0.6, 0.3, 0.9]}
        self.assertIsNone(_angle_consensus([(0, [first]), (2, [second])], category_thresholds(),
                                            {"paper": 0.96}, {"other": 0.02}))

    def test_single_component_required_for_framing(self):
        image = Image.new("RGB", (320, 240), "white")
        self.assertIsNone(close_item(image))
        draw = ImageDraw.Draw(image)
        draw.rectangle((3, 30, 142, 210), fill="navy")
        draw.rectangle((177, 30, 316, 210), fill="navy")
        self.assertIsNone(close_item(image))


if __name__ == "__main__":
    unittest.main()
