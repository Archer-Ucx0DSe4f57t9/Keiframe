"""Target and route are wave rules, independent of observed spawn positions."""

from dataclasses import dataclass


@dataclass(frozen=True)
class WaveHint:
    target: str
    route: str
    description: str
    compact: str = ""

    @property
    def label(self):
        return f"{self.target} {self.route}"

    @property
    def detail(self):
        return f"{self.description} · {self.route}"


_HINTS = {
    1: WaveHint("玩家1", "陆", "玩家1"),
    2: WaveHint("交晶点", "空", "水晶投放处"),
    3: WaveHint("随机建筑", "陆/空", "玩家的一座随机建筑"),
    4: WaveHint("分兵两路", "陆/空", "分兵两路，双方各一座随机建筑", "分兵"),
    5: WaveHint("主矿间", "陆/空", "两名玩家的主矿之间"),
    6: WaveHint("主矿间", "陆", "两名玩家的主矿之间"),
    7: WaveHint("最近基地", "陆", "最近的基地类建筑"),
}


def wave_hint(wave):
    return _HINTS[min(wave, 7)]


# Only these exact time/text pairs identify shipped rows. The standard
# database's overtime spacing is independent of the live predictor's period.
_LEGACY = {
    (210, "左侧地面"): 1,
    (360, "左侧空投点"): 2,
    (540, "左侧"): 3,
    (720, "左侧"): 4,
    (900, "左侧 & 右侧T5"): 5,
    (1080, "左侧"): 6,
    (1260, "左侧"): 7,
    (1440, "左侧"): 8,
    **{(1620 + i * 180, "左侧"): 9 + i for i in range(6)},
}
_BUILTIN = {
    **_LEGACY,
    **{(second, wave_hint(wave).label): wave for (second, _), wave in _LEGACY.items()},
}


def builtin_wave(second, text):
    return _BUILTIN.get((second, (text or "").strip()))
