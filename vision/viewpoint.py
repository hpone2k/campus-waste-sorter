"""Measure tight framing and undo the context margin in source coordinates."""

import cv2
import numpy as np
from PIL import ImageOps


def close_item(image):
    """Locate one large foreground region against a consistent corner background."""
    thumb = image.copy()
    thumb.thumbnail((128, 128))
    pixels = np.asarray(thumb, dtype=np.int16)
    h, w = pixels.shape[:2]
    if min(w, h) < 16:
        return None
    cw, ch = max(1, round(w * 0.05)), max(1, round(h * 0.05))
    corners = np.concatenate([part.reshape(-1, 3) for part in (
        pixels[:ch, :cw], pixels[-ch:, :cw], pixels[:ch, -cw:], pixels[-ch:, -cw:])])
    color = np.median(corners, axis=0)
    noise = np.percentile(np.max(np.abs(corners - color), axis=1), 70)
    mask = (np.max(np.abs(pixels - color), axis=2) > max(22, 1.6 * noise)).astype(np.uint8)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    _, _, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    regions = sorted(stats[1:], key=lambda row: row[cv2.CC_STAT_AREA], reverse=True)
    if noise > 52 or not regions:
        return None
    x, y, bw, bh, area = regions[0]
    if not 0.09 <= area / (w * h) <= 0.94 or (len(regions) > 1 and regions[1][4] > area * 0.20):
        return None
    box = [x / w, y / h, (x + bw) / w, (y + bh) / h]
    if max(bw / w, bh / h) < 0.70 or min(box[0], box[1], 1 - box[2], 1 - box[3]) > 0.10:
        return None
    return [float(x) for x in box], tuple(int(x) for x in color)


def context_image(image, color):
    px, py = max(1, round(image.width * 0.2)), max(1, round(image.height * 0.2))
    return ImageOps.expand(image, (px, py, px, py), color), (px, py)


def unpad_box(box, image, padding):
    px, py = padding
    w, h = image.size
    x1, y1, x2, y2 = box
    restored = [((w + 2 * px) * x1 - px) / w, ((h + 2 * py) * y1 - py) / h,
                ((w + 2 * px) * x2 - px) / w, ((h + 2 * py) * y2 - py) / h]
    return [round(max(0.0, min(1.0, coordinate)), 5) for coordinate in restored]
