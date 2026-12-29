"""Manual screenshot fallback. Crops have no game-window calibration or slot grid."""
from __future__ import annotations

from lolhex.vision.detector import _takes_upscale
from lolhex.vision.matcher import NameMatcher
from lolhex.vision.ocr import OCR


def cropped_slots(frame, matcher: NameMatcher) -> list[str]:
    # RapidOCR otherwise enlarges even a title-only strip to 736 px high.
    detect = OCR.get().detect
    options = {"max_upscale": 1.5} if _takes_upscale(detect) else {}
    hits = []
    for line in detect(frame, **options):
        if line.score < .65:
            continue
        aid, score = matcher.match(line.text)
        if aid:
            hits.append((line, aid, score))

    # A card's title and description are both centered. Cluster by x before
    # ordering so small OCR offsets don't scramble a vertical stack of cards.
    columns = []
    left = None
    for hit in sorted(hits, key=lambda entry: entry[0].cx):
        if left is None or hit[0].cx - left > frame.shape[1] * .10:
            columns.append([])
            left = hit[0].cx
        columns[-1].append(hit)

    slots = []
    for column in columns:
        if len(columns) > 1:
            # A description can itself mention another augment. Prefer a
            # strong, large title per card, then the upper line on a tie.
            column = [max(column, key=lambda h: (h[2], h[0].h, -h[0].cy, h[0].score))]
        else:
            column.sort(key=lambda h: h[0].cy)
        for _, aid, _ in column:
            if aid not in slots:
                slots.append(aid)
                if len(slots) == 4:
                    return slots
    return slots
