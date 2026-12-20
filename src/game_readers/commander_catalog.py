"""合作模式指挥官，按游戏内选择网格排列。"""

from dataclasses import dataclass


@dataclass(frozen=True)
class CommanderEntry:
    grid: str
    canonical_en: str
    display_zh: str
    race: str
    icon_filename: str

    @property
    def portrait_filename(self):
        slug = self.canonical_en.lower().replace(" ", "")
        return f"{self.grid} Ui_loading_coop_hero_{slug}.png"


UNKNOWN_COMMANDER_ICON = "unknown.png"
COMMANDERS = (
    CommanderEntry("1-1", "Raynor", "雷诺", "Terran", "raynor.png"),
    CommanderEntry("1-2", "Kerrigan", "凯瑞甘", "Zerg", "kerrigan.png"),
    CommanderEntry("1-3", "Artanis", "阿塔尼斯", "Protoss", "artanis.png"),
    CommanderEntry("1-4", "Swann", "斯旺", "Terran", "swann.png"),
    CommanderEntry("1-5", "Zagara", "扎加拉", "Zerg", "zagara.png"),
    CommanderEntry("1-6", "Vorazun", "沃拉尊", "Protoss", "vorazun.png"),
    CommanderEntry("1-7", "Karax", "凯拉克斯", "Protoss", "karax.png"),
    CommanderEntry("1-8", "Abathur", "阿巴瑟", "Zerg", "abathur.png"),
    CommanderEntry("1-9", "Alarak", "阿拉纳克", "Protoss", "alarak.png"),
    CommanderEntry("1-10", "Nova", "诺娃", "Terran", "nova.png"),
    CommanderEntry("2-1", "Stukov", "斯托科夫", "Zerg", "stukov.png"),
    CommanderEntry("2-2", "Fenix", "菲尼克斯", "Protoss", "fenix.png"),
    CommanderEntry("2-3", "Dehaka", "德哈卡", "Zerg", "dehaka.png"),
    CommanderEntry("2-4", "Han and Horner", "霍纳与汉", "Terran", "horner.png"),
    CommanderEntry("2-5", "Tychus", "泰凯斯", "Terran", "tychus.png"),
    CommanderEntry("2-6", "Zeratul", "泽拉图", "Protoss", "zeratul.png"),
    CommanderEntry("2-7", "Stetmann", "斯台特曼", "Zerg", "stetmann.png"),
    CommanderEntry("2-8", "Mengsk", "蒙斯克", "Terran", "mengsk.png"),
)
_BY_NAME = {entry.canonical_en: entry for entry in COMMANDERS}


def get_commander_entry(canonical_en):
    return _BY_NAME.get(canonical_en) if isinstance(canonical_en, str) else None


def get_commander_display_name(canonical_en, language="zh"):
    entry = get_commander_entry(canonical_en)
    if entry is None:
        return None
    return entry.canonical_en if language == "en" else entry.display_zh


def get_commander_race(canonical_en):
    entry = get_commander_entry(canonical_en)
    return entry.race if entry else None


def get_commander_icon_filename(canonical_en: str | None) -> str:
    entry = get_commander_entry(canonical_en)
    return entry.icon_filename if entry else UNKNOWN_COMMANDER_ICON
