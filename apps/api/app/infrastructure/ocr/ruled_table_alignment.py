"""Read physical cell occupancy; never recognize or invent cell text."""

from __future__ import annotations

from io import BytesIO

from PIL import Image, ImageFilter, ImageStat

from app.domain.network_policy.contracts import MAX_OCR_IMAGE_PIXELS


def ruled_body_occupancy(
    image_bytes: bytes,
    *,
    image_size: tuple[int, int],
    box: list[int],
    columns: int,
    body_rows: int,
) -> list[list[bool]] | None:
    """Require one full header band and a fully ruled, unmerged body.

    shortcut: unruled, rotated or ambiguous grids stay rejected; use a calibrated
    cell recognizer before widening recovery to those layouts.
    """
    if not image_bytes or not 0 < image_size[0] * image_size[1] <= MAX_OCR_IMAGE_PIXELS:
        return None
    if len(box) != 4 or not all(type(v) is int for v in box):
        return None
    left, top, right, bottom = box
    if not (0 <= left < right <= image_size[0] and 0 <= top < bottom <= image_size[1]):
        return None
    try:
        with Image.open(BytesIO(image_bytes)) as image:
            if image.size != image_size:
                return None
            ink = image.crop(tuple(box)).convert("L").point(lambda p: 255 if p < 210 else 0)
    except (OSError, ValueError, Image.DecompressionBombError):
        return None
    xs = _lines(ink.resize((ink.width, 1), Image.Resampling.BOX), 0.7)
    ys = _lines(ink.resize((1, ink.height), Image.Resampling.BOX), 0.6)
    if len(ys) != body_rows + 2 or not xs:
        return None
    # Open outside borders are established by agreeing horizontal-line endpoints.
    endpoints = [
        ink.crop((0, max(0, y - 1), ink.width, min(ink.height, y + 2))).getbbox() for y in ys
    ]
    if any(b is None for b in endpoints):
        return None
    tolerance = max(3, round(min(ink.size) * 0.01))
    for side, position in ((0, 0), (2, -1)):
        edges = [b[side] - (side == 2) for b in endpoints]
        if max(edges) - min(edges) > tolerance:
            return None
        edge = round(sum(edges) / len(edges))
        if side == 0 and edge < xs[0] - tolerance:
            xs.insert(0, edge)
        elif side == 2 and edge > xs[-1] + tolerance:
            xs.append(edge)
        elif abs(edge - xs[position]) > tolerance:
            return None
    if len(xs) != columns + 1:
        return None
    if min(b - a for a, b in zip(xs, xs[1:])) < 12 or min(b - a for a, b in zip(ys, ys[1:])) < 12:
        return None
    lines = ink.filter(ImageFilter.MaxFilter(5))
    for top, bottom in zip(ys[1:], ys[2:]):
        for x in xs[1:-1]:
            if ImageStat.Stat(lines.crop((x, top + 3, x + 1, bottom - 3))).mean[0] < 0.7 * 255:
                return None
    for y in ys[1:]:
        for left, right in zip(xs, xs[1:]):
            if ImageStat.Stat(lines.crop((left + 3, y, right - 3, y + 1))).mean[0] < 0.7 * 255:
                return None
    occupied = []
    for top, bottom in zip(ys[1:], ys[2:]):
        margin = max(2, round((bottom - top) * 0.15))
        row = []
        for left, right in zip(xs, xs[1:]):
            if right - left <= 2 * margin:
                return None
            cell = ink.crop((left + margin, top + margin, right - margin, bottom - margin))
            count = ImageStat.Stat(cell).sum[0] / 255
            if 0 < count < 8:
                return None
            row.append(count >= 8)
        occupied.append(row)
    return occupied


def _lines(profile: Image.Image, fraction: float) -> list[int]:
    groups: list[list[int]] = []
    for index, value in enumerate(profile.tobytes()):
        if value <= fraction * 255:
            continue
        if not groups or index - groups[-1][-1] > 3:
            groups.append([])
        groups[-1].append(index)
    return [round(sum(group) / len(group)) for group in groups]
