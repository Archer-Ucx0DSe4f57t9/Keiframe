"""Vermillion's in-memory view of the map DAO rows and prediction snapshot."""

from dataclasses import dataclass

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QColor
from PyQt5.QtWidgets import QAbstractItemView, QTableWidgetItem

from src import config
from src.map_handlers.vermillion.observations import DisplayState, WaveSnapshot
from src.map_handlers.vermillion.timing import BASE, PERIOD


MAP_NAME = "熔火危机"
# These are identifiers for shipped data only. Never display them as a
# forecast of where units will spawn.
_BUILTIN = {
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


def clock(second):
    minutes, seconds = divmod(round(second), 60)
    return f"{minutes:02d}:{seconds:02d}"


@dataclass(frozen=True)
class Event:
    second: int
    label: str
    text: str
    army: str
    sound: str
    hero: str


@dataclass
class Schedule:
    original: list[Event]
    waves: dict[int, Event]
    static: dict[int, Event]

    @classmethod
    def parse(cls, rows):
        original, waves, static = [], {}, {}
        for index, row in enumerate(rows):
            when = row["time"]
            event = Event(int(when["value"]), str(when["label"]),
                          *(row.get(k) or "" for k in ("event", "army", "sound", "hero")))
            original.append(event)
            wave = _BUILTIN.get((event.second, event.text.strip()))
            if wave is None:
                static[index] = event
            elif wave in waves:
                return None
            else:
                waves[wave] = event
        if not BASE.keys() <= waves.keys():
            return None
        return cls(original, waves, static)


class VermillionTimeline:
    def __init__(self, table, label):
        self.table = table
        self.label = label
        self._key = None

    def bind(self, schedule):
        self.schedule = schedule
        self._widths = [self.table.columnWidth(c) for c in range(3)]
        self._key = None

    def _row(self, index, identity, stamp, text, metadata, color, background, height):
        fields = (stamp, text, metadata.army if metadata else "",
                  metadata.sound if metadata else "", metadata.hero if metadata else "")
        for col, field in enumerate(fields):
            item = QTableWidgetItem(field)
            item.setData(Qt.UserRole, identity)
            item.setTextAlignment(Qt.AlignLeft | Qt.AlignVCenter)
            item.setForeground(color)
            item.setBackground(background)
            if col == 1:
                item.setToolTip(text.replace("\n", " "))
            self.table.setItem(index, col, item)
        self.table.setRowHeight(index, height)

    def restore(self):
        self.label.clear()
        self.label.hide()
        if self._key is None:
            return
        self._key = None
        for column, width in enumerate(self._widths):
            self.table.setColumnWidth(column, width)
        self.table.setRowCount(len(self.schedule.original))
        for i, event in enumerate(self.schedule.original):
            self._row(i, ("static", i), event.label, event.text, event,
                      QColor("white"), QColor(Qt.transparent),
                      self.table.verticalHeader().defaultSectionSize())

    def render(self, snap: WaveSnapshot, now):
        waiting = snap.display_state == DisplayState.WAITING
        minutes, seconds = divmod(snap.remaining, 60)
        self.label.setText("(待出现)" if waiting else f"({minutes}:{seconds:02d})")
        self.label.show()

        table = self.table
        width = table.viewport().width()
        passed = tuple(i for i, event in self.schedule.static.items() if event.second < now)
        key = (snap.rows, snap.expected_at, snap.window_start, snap.window_end, passed, width)
        if key == self._key:
            return
        self._key = key
        table.setUpdatesEnabled(False)
        try:
            self._render_rows(snap, passed, width)
        finally:
            table.setUpdatesEnabled(True)

    def _render_rows(self, snap, passed, width):
        table = self.table
        metrics = table.fontMetrics()
        stamp_width = max(metrics.horizontalAdvance(s) for s in ("00:00", "--:--", clock(snap.expected_at))) + 12
        army_width = max(metrics.horizontalAdvance(e.army) for e in self.schedule.waves.values()) + 12
        army_width = min(army_width, max(32, width // 4))
        main_width = max(1, width - stamp_width - army_width)
        for col, size in enumerate((stamp_width, main_width, army_width)):
            table.setColumnWidth(col, size)

        rows = [(event.second, "static", i, event.label, event.text, event, i in passed)
                for i, event in self.schedule.static.items()]
        for wave in range(1, max(8, snap.next_wave) + 1):
            metadata = self.schedule.waves.get(wave)
            stamp = "--:--"
            text = f"第{wave}波"
            if wave < snap.next_wave:
                seen = snap.rows[wave - 1].first_seen
                if seen is None:
                    text += " 未确认"
                    position = BASE.get(wave, 1620 + (wave - 9) * PERIOD)
                else:
                    stamp = clock(seen)
                    text += " ✓"
                    position = seen
            elif wave == snap.next_wave:
                position = snap.expected_at
                stamp = clock(position)
                interval = f"{clock(snap.window_start)}～{clock(snap.window_end)}"
                if snap.window_start == snap.window_end:
                    text += " 预计"
                else:
                    options = (f"{text} 预计 {interval}", f"{text} {interval}", f"{wave}波 {interval}",
                               f"{text} 预计\n{interval}",
                               f"{wave}波\n{clock(snap.window_start)}～\n{clock(snap.window_end)}")
                    for text in options:
                        if all(metrics.horizontalAdvance(line) + 12 <= main_width
                               for line in text.splitlines()):
                            break
            else:
                position = BASE[wave]
            rows.append((position, "wave", wave, stamp, text, metadata, wave < snap.next_wave))

        table.setRowCount(len(rows))
        focus = 0
        for row, (_, kind, number, stamp, text, event, past) in enumerate(sorted(rows)):
            current = kind == "wave" and number == snap.next_wave
            color = QColor("gray" if past else "white")
            background = QColor(Qt.transparent)
            if current:
                focus = row
                color = QColor(*config.TABLE_NEXT_FONT_COLOR[:3])
                background = QColor(*config.TABLE_NEXT_FONT_BG_COLOR)
            height = table.verticalHeader().defaultSectionSize()
            lines = text.count("\n") + 1
            if lines > 1:
                height = max(height + (lines - 1) * metrics.lineSpacing(),
                             metrics.lineSpacing() * lines + 6)
            elif kind == "static" and metrics.horizontalAdvance(text) + 12 > main_width:
                height = max(height, metrics.boundingRect(
                    0, 0, max(1, main_width - 12), 0, Qt.TextWordWrap, text
                ).height() + 6)
            self._row(row, (kind, number), stamp, text, event, color, background, height)
        table.scrollToItem(table.item(focus, 0), QAbstractItemView.PositionAtCenter)
