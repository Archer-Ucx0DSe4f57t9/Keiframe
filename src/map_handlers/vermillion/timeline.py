"""Vermillion's in-memory view of the map DAO rows and prediction snapshot."""

from dataclasses import dataclass

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QColor
from PyQt5.QtWidgets import QAbstractItemView, QTableWidgetItem

from src import config
from src.map_handlers.map_event_manager import EVENT_ALERT_ROLE
from src.map_handlers.vermillion.observations import DisplayState, WaveSnapshot
from src.map_handlers.vermillion.timing import BASE, PERIOD
from src.map_handlers.vermillion.wave_text import builtin_wave, wave_hint


MAP_NAME = "熔火危机"


def clock(second):
    minutes, seconds = divmod(round(second), 60)
    return f"{minutes:02d}:{seconds:02d}"


def _fit(metrics, width, *options):
    for option in options:
        if all(metrics.horizontalAdvance(line) + 12 <= width for line in option.splitlines()):
            return option
    return options[-1]


def _wave_label(wave, metrics, width):
    hint = wave_hint(wave)
    short = hint.compact or hint.target
    return _fit(metrics, width, hint.label, f"{short} {hint.route}", f"{short}\n{hint.route}")


def _row_height(table, text):
    lines = text.count("\n") + 1
    height = table.verticalHeader().defaultSectionSize()
    if lines == 1:
        return height
    spacing = table.fontMetrics().lineSpacing()
    return max(height + (lines - 1) * spacing, spacing * lines + 6)


def format_standard_wave(table, index, second, text):
    """Also used when a partial or duplicate schedule disables live prediction."""
    wave = builtin_wave(second, text)
    if wave is None:
        return
    item = table.item(index, 1)
    label = _wave_label(wave, table.fontMetrics(), table.columnWidth(1))
    detail = wave_hint(wave).detail
    item.setText(label)
    item.setToolTip(detail)
    item.setData(EVENT_ALERT_ROLE, detail)
    table.setRowHeight(index, _row_height(table, label))


def _forecast(snap, metrics, width):
    number = f"第{snap.next_wave}波"
    if snap.window_start == snap.window_end:
        return _fit(metrics, width, f"{number} 预计", f"{number}\n预计")
    start, end = clock(snap.window_start), clock(snap.window_end)
    return _fit(metrics, width, f"{number} {start}～{end}", f"{number}\n{start}～{end}",
                f"{number}\n{start}～\n{end}")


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
            wave = builtin_wave(event.second, event.text)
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

    def _row(self, index, identity, stamp, text, metadata, color, background, height, tooltip=None):
        fields = (stamp, text, metadata.army if metadata else "",
                  metadata.sound if metadata else "", metadata.hero if metadata else "")
        for col, field in enumerate(fields):
            item = QTableWidgetItem(field)
            item.setData(Qt.UserRole, identity)
            item.setTextAlignment(Qt.AlignLeft | Qt.AlignVCenter)
            item.setForeground(color)
            item.setBackground(background)
            if col == 1:
                item.setToolTip(tooltip or text.replace("\n", " "))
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
            format_standard_wave(self.table, i, event.second, event.text)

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

        rows = [(event.second, "static", i, event.label, event.text, event, i in passed, None)
                for i, event in self.schedule.static.items()]
        for wave in range(1, max(8, snap.next_wave) + 1):
            metadata = self.schedule.waves.get(wave)
            stamp = "--:--"
            text = _wave_label(wave, metrics, main_width)
            tooltip = wave_hint(wave).detail
            if wave < snap.next_wave:
                seen = snap.rows[wave - 1].first_seen
                if seen is None:
                    status = "未确认"
                    position = BASE.get(wave, 1620 + (wave - 9) * PERIOD)
                else:
                    stamp = clock(seen)
                    status = "✓"
                    position = seen
                text = _fit(metrics, main_width, f"{text} {status}", f"{text}\n{status}")
                tooltip += f" {status}"
            elif wave == snap.next_wave:
                position = snap.expected_at
                stamp = clock(position)
                forecast = _forecast(snap, metrics, main_width)
                text += "\n" + forecast
                tooltip += "｜" + forecast.replace("\n", " ")
            else:
                position = BASE[wave]
            rows.append((position, "wave", wave, stamp, text, metadata, wave < snap.next_wave, tooltip))

        table.setRowCount(len(rows))
        focus = 0
        for row, (_, kind, number, stamp, text, event, past, tooltip) in enumerate(sorted(rows)):
            current = kind == "wave" and number == snap.next_wave
            color = QColor("gray" if past else "white")
            background = QColor(Qt.transparent)
            if current:
                focus = row
                color = QColor(*config.TABLE_NEXT_FONT_COLOR[:3])
                background = QColor(*config.TABLE_NEXT_FONT_BG_COLOR)
            height = _row_height(table, text)
            if kind == "static" and "\n" not in text and metrics.horizontalAdvance(text) + 12 > main_width:
                height = max(height, metrics.boundingRect(
                    0, 0, max(1, main_width - 12), 0, Qt.TextWordWrap, text
                ).height() + 6)
            self._row(row, (kind, number), stamp, text, event, color, background, height, tooltip)
        table.scrollToItem(table.item(focus, 0), QAbstractItemView.PositionAtCenter)
