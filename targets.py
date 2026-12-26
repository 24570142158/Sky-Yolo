"""YOLO boxes, candle grouping and tracking anchors in 1280 x 720 coordinates."""
from dataclasses import dataclass
import math
from statistics import median


@dataclass(frozen=True)
class Box:
    x: float
    y: float
    width: float
    height: float

    @property
    def center(self):
        return self.x, self.y

    @property
    def foot(self):
        return self.x, self.y + self.height / 2


def labelled_boxes(detections, label):
    for det in detections:
        if det['label'] != label:
            continue
        x, y, r, b = det['xyxy']
        if 0 <= x < r <= 1280 and 0 <= y < b <= 720:
            yield Box((x + r) / 2, (y + b) / 2, r - x, b - y), det


def boxes(detections, label):
    return (box for box, _ in labelled_boxes(detections, label))


def same_candle_group(box, group):
    # Check the whole span as well as the nearest gap so a row cannot chain
    # indefinitely. Similar bases and heights keep different depths apart.
    nearest = math.inf
    for other, _ in group:
        height = min(box.height, other.height)
        dx = abs(box.x - other.x)
        if (height < .7 * max(box.height, other.height)
                or abs(box.foot[1] - other.foot[1]) > max(3., .32 * height)
                or dx > max(16., 1.7 * height)):
            return False
        nearest = min(nearest, dx / max(12., height))
    return nearest <= 1.


def navigation_targets(detections, name):
    """Pair each tracking anchor with its overlay detection, leaving YOLO output intact."""
    items = list(labelled_boxes(detections, name))
    if name != 'small_red_candle' or len(items) < 2:
        return items

    groups = []
    for box, det in sorted(items, key=lambda item: (item[0].x, item[0].y, item[0].height)):
        for group in reversed(groups):
            if same_candle_group(box, group):
                group.append((box, det))
                break
        else:
            groups.append([(box, det)])

    targets = []
    for group in groups:
        if len(group) == 1:
            targets.append(group[0])
            continue
        # Draw the full extent, but don't let a taller union change movement
        # estimates or the scale gate when individual candles disappear.
        xs, ys, rs, bs = zip(*(det['xyxy'] for _, det in group))
        left, right = min(xs), max(rs)
        height = median(box.height for box, _ in group)
        anchor = Box((left + right) / 2, median(bs) - height / 2, right - left, height)
        best = max((det for _, det in group), key=lambda d: d.get('score', 0))
        targets.append((anchor, dict(best, xyxy=[left, min(ys), right, max(bs)])))
    return targets


def candle_overlay(detections):
    """Group candles for observation without claiming a navigation lock."""
    name = 'small_red_candle'
    targets = navigation_targets(detections, name)
    if len(targets) == sum(d['label'] == name for d in detections):
        return detections
    return [d for d in detections if d['label'] != name] + [d for _, d in targets]
