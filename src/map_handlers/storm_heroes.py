"""Replay a match's attack waves. Forecasting a future row never spends a live quota."""

from bisect import bisect_right
from dataclasses import dataclass
from math import dist


# Mission thresholds include the 5-second lead in CT_AmonHero_GrantPoolAtMissionTime.
GRANTS = (0, 295, 295, *range(385, 836, 90), *range(895, 1196, 60))
HEROES = "雷泰德技诺炸泽主烤"
NAMES = dict(zip(HEROES, ("雷诺", "泰凯斯", "德哈卡", "凯拉克斯", "诺娃",
                         "扎加拉", "泽拉图", "阿塔尼斯", "凯瑞甘")))
NAMES.update({"1": "随机一组", "2": "随机二组", "3": "随机三组"})


def storm_active(mutators):
    return any(str(m).casefold() == "heroesfromthestorm" for m in mutators or ())


def granted_at(second):
    return bisect_right(GRANTS, second) + max(0, (second - GRANTS[-1]) // 30)


def hero_code(index):
    """Zero-based global summon index, not attack number."""
    return HEROES[index] if index < 9 else str(index % 3 + 1)


@dataclass(frozen=True)
class Wave:
    second: int
    key: str
    limit: int = 6
    origin: tuple[float, float] | None = None


def forecast(waves):
    """Stable ties: callers supply ordinary waves before optional thefts."""
    results = {}
    spent = 0
    last = None
    for wave in sorted(waves, key=lambda w: w.second):
        if wave.limit <= 0:
            continue
        # Unknown locations are not evidence that two independent waves coincide.
        if (last and wave.second - last.second < 10
                and last.origin is not None and wave.origin is not None
                and dist(wave.origin, last.origin) < 5):
            continue
        last = wave  # Galaxy restarts the timer even with an empty pool.
        count = min(granted_at(wave.second) - spent, wave.limit)
        batch = "".join(hero_code(n) for n in range(spent, spent + count))
        results[wave.key] = results.get(wave.key, "") + batch
        spent += count
    return results


def describe(code):
    if not code:
        return "预计无英雄"
    if "/" in code:
        return " 或 ".join(describe(part) if part != "无" else "无" for part in code.split("/"))
    return "预计风暴英雄  " + "、".join(NAMES[c] for c in code)


def row_seconds(row):
    time = row["time"]
    if time.get("value") is not None:
        return int(time["value"])
    seconds = 0
    for part in time["label"].split(":"):
        seconds = seconds * 60 + int(part)
    return seconds


# Sending is after assembly on Temple. Delays include ~5 s for spawn and release.
_TEMPLE_DELAY = {
    "A": {195: 20, 255: 35, 360: 25, 405: 20, 450: 20, 540: 20, 600: 25,
          660: 25, 720: 25, 750: 25, 795: 25, 1080: 25, 1095: 35,
          1200: 20, 1320: 23},
    "B": {190: 15, 250: 35, 360: 25, 405: 20, 450: 20, 540: 15, 600: 25,
          660: 20, 720: 25, 750: 25, 815: 25, 1080: 25, 1095: 35, 1200: 25},
}


def _temple_limits(event, center):
    if event.startswith(("后", "空投", "撕裂")):
        return ()
    if event.startswith("3方"):
        return (1, 1, 6)
    if event.startswith(("双侧", "左+右")):
        return (1, 1)
    if event.startswith("中") or (center and "/中" in event):
        return (6,)
    return (1,)


# Fixed infected attacks also call WaveSent between the visible night-end drops.
_NIGHTS = (
    (0, 40), (0, 0, 40, 60), (0, 0, 0, 20, 20, 40, 70),
    (20, 50, 70, 90), (10, 10, 10, 40, 40, 40, 40, 70, 70, 80, 100, 100),
    (0, 0, 0, 30, 30, 30, 30, 60, 60, 70, 90, 90),
)


def map_waves(name, rows, *, alternate=False):
    """Convert reminders to calls, ignoring objectives with no WaveSent hook."""
    if name in ("营救矿工", "黑暗杀星"):
        return  # Keep the existing no-visible-hero convention for transport drops.
    if name == "亡者之夜":
        end = max((row_seconds(row) for row in rows), default=0)
        for night, start in enumerate(range(210, end + 1, 450)):
            for offset in _NIGHTS[min(night, len(_NIGHTS) - 1)]:
                yield Wave(start + offset, "infected")

    for index, row in enumerate(rows):
        event = (row.get("event") or "").strip()
        t = row_seconds(row)
        key = f"map_event_{index}"
        if not event or t <= 0:
            continue
        if name.startswith("往日神庙-"):
            delay = _TEMPLE_DELAY.get(name[-1], {}).get(t, 20)
            for limit in _temple_limits(event, alternate):
                yield Wave(t + delay, key, limit)
            continue
        if name.startswith("机会渺茫-"):
            yield Wave(t, key, 6 if "红" in event else 1)
            continue
        if name == "湮灭快车" and "红" not in event:
            continue
        if name.startswith("虚空撕裂-") and event.startswith("撕裂"):
            continue
        if name == "虚空降临" and alternate and "奖励" in event:
            continue
        if name in ("死亡摇篮", "聚铁成兵", "熔火危机") and t == 60 and not row.get("army"):
            continue
        if name == "熔火危机" and ("空投" in event or (alternate and t in (540, 720, 900))):
            continue
        yield Wave(t, key)
        if name in ("天界封锁", "虚空撕裂-左", "虚空撕裂-右") and event == "左+右":
            yield Wave(t, key)


class StormTimeline:
    """One selected map. Rebuild from the full history, including completed thefts."""

    def __init__(self, name, rows):
        self.name = name
        self.base = tuple(map_waves(name, rows))
        self.alternate = ()
        if name in ("往日神庙-B", "虚空降临", "熔火危机"):
            self.alternate = tuple(map_waves(name, rows, alternate=True))

    def predictions(self, thefts=()):
        result = forecast(self.base + thefts)
        if self.alternate:
            other = forecast(self.alternate)
            for key, code in result.items():
                if code != other.get(key, ""):
                    result[key] = (code or "无") + "/" + (other.get(key) or "无")
        return result
