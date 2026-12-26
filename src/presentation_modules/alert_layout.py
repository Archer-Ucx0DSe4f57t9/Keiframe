"""SC2 client-pixel layout shared by the editor and the live presenters."""
from dataclasses import dataclass

ANCHORS = ("top_left", "top", "top_right", "left", "center", "right",
           "bottom_left", "bottom", "bottom_right")
FOLLOW = {"countdown": "map", "artifact": "common",
          "enemy_composition": "common", "map_variant": "common"}
OFFSETS = {"map": "TOAST", "mutator": "MUTATOR_ALERT",
           "common": "ARTIFACT_ALERT", "supply": "SUPPLY_ALERT"}
DEFAULT_XY = {"map": (19, 540), "mutator": (19, 324),
              "common": (800, 120), "supply": (1800, 40)}
GROUPS = (*OFFSETS, *FOLLOW)


def position(anchor, dx, dy, mode="auto"):
    return dict(anchor=anchor, dx=dx, dy=dy, anchor_mode=mode)


def defaults():
    # New installs have a known 1080p reference. Missing legacy entries do not.
    return {"version": 1, "follow": FOLLOW.copy(), "positions": {
        "map": position("left", 19, 16),
        "mutator": position("left", 19, -200),
        "common": position("top", 0, 120),
        "supply": position("top_right", -30, 40),
    }}


def supported(raw):
    return (isinstance(raw, dict) and type(raw.get("version", 1)) is int
            and raw.get("version", 1) == 1)


def _pixel(value):
    return type(value) is int and abs(value) <= 1_000_000


def normalize(raw):
    """An empty positions mapping means use legacy pixels, without migration."""
    result = {"version": 1, "positions": {}, "follow": FOLLOW.copy()}
    if not supported(raw):
        return result
    positions = raw.get("positions")
    if isinstance(positions, dict):
        for key, item in positions.items():
            if key not in GROUPS or not isinstance(item, dict):
                continue
            mode = item.get("anchor_mode", "auto")
            if (item.get("anchor") in ANCHORS and mode in ("auto", "manual")
                    and _pixel(item.get("dx")) and _pixel(item.get("dy"))):
                result["positions"][key] = position(item["anchor"], item["dx"], item["dy"], mode)
    follow = raw.get("follow")
    if isinstance(follow, dict):
        for key in FOLLOW:
            if follow.get(key, FOLLOW[key]) is None and key in result["positions"]:
                result["follow"][key] = None
    return result


def legacy_positions(values):
    result = {}
    for key, prefix in OFFSETS.items():
        for axis, fallback in zip("XY", DEFAULT_XY[key]):
            name = f"{prefix}_OFFSET_{axis}"
            value = values.get(name)
            result[name] = value if _pixel(value) else fallback
    return result


def group_for(layout, source):
    return layout["follow"].get(source) or source


def rule_for(layout, legacy, group):
    rule = layout["positions"].get(group)
    if rule:
        return rule
    prefix = OFFSETS[FOLLOW.get(group, group)]
    return position("top_left", legacy[prefix + "_OFFSET_X"], legacy[prefix + "_OFFSET_Y"])


def _origin(anchor, screen, size):
    index = ANCHORS.index(anchor)
    return tuple(round((span - extent) * factor / 2)
                 for span, extent, factor in zip(screen, size, (index % 3, index // 3)))


def capture(rect, screen, anchor=None, previous=None):
    """Derive offsets without snapping the rectangle or losing a half-pixel."""
    x, y, w, h = rect
    mode = "manual" if anchor else "auto"
    if anchor is None:
        def distance(name):
            i = ANCHORS.index(name)
            return ((2*x + w - screen[0]*(i % 3)) ** 2
                    + (2*y + h - screen[1]*(i // 3)) ** 2, name != previous)
        anchor = min(ANCHORS, key=distance)
    ox, oy = _origin(anchor, screen, (w, h))
    return position(anchor, x - ox, y - oy, mode)


def place(rule, screen, size, margin=0):
    ox, oy = _origin(rule["anchor"], screen, size)
    x, y = ox + rule["dx"], oy + rule["dy"]
    return (max(margin, min(x, screen[0] - size[0] - margin)),
            max(margin, min(y, screen[1] - size[1] - margin)), *size)


@dataclass(frozen=True)
class Row:
    source: str
    identity: str
    width: int
    height: int
    slot: int = 0

    @property
    def key(self):
        return self.source, self.identity


def arrange(rows, layout, legacy, screen):
    """Return group and row rectangles. Input order is arrival order."""
    by_group = {}
    for row in rows:
        by_group.setdefault(group_for(layout, row.source), []).append(row)
    groups, rects = {}, {}
    for group, members in by_group.items():
        if group in ("map", "countdown"):
            members.sort(key=lambda r: (not r.identity.startswith("map_event"), r.identity))
        rule = rule_for(layout, legacy, group)
        index = ANCHORS.index(rule["anchor"])
        width = max(r.width for r in members)
        if group == "mutator":
            # Keep holes for inactive mutators, as in notify_mutator_names.
            step = max(r.height for r in members)
            height = (max(r.slot for r in members) + 1) * step
        else:
            height = sum(r.height for r in members)
        box = place(rule, screen, (width, height), 8 if group == "supply" else 0)
        groups[group] = box
        x, y = box[:2]
        cursor = 0
        for row in members:
            left = x + round((width - row.width) * (index % 3) / 2)
            offset = row.slot * step if group == "mutator" else cursor
            top = y + (height - offset - row.height if index >= 6 else offset)
            rects[row.key] = (left, top, row.width, row.height)
            cursor += row.height
    return groups, rects
