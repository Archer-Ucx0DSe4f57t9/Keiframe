"""One native-panel stream and one wave schedule per Cradle of Death game."""

import threading
from functools import partial
from queue import Empty, SimpleQueue

from .geometry import native_panel
from .phase_detector import CradleOfDeathPhaseDetector
from .reader import CountdownReader
from .wave_manager import CradleOfDeathWaveManager


class CradleOfDeathMapHandler:
    def __init__(self, game_id, toast_manager, logger, reader_factory=None, *, language="zh"):
        self.game_id = game_id
        self.language = language
        self.logger = logger
        self.waves = CradleOfDeathWaveManager(toast_manager, logger)
        self._reader_factory = reader_factory or partial(CountdownReader, language=language)
        self._events = SimpleQueue()
        self._condition = threading.Condition()
        self._pending = None
        self._stopped = False
        self._thread = threading.Thread(target=self._run, name="CradleOfDeathOCR", daemon=True)

    def start(self):
        self._thread.start()

    def capture(self, frame, timestamp, game_second):
        """Capture thread. Retain only the latest small panel, never the full frame."""
        item = native_panel(frame, self.language)
        if item is None:
            return
        panel, width = item
        with self._condition:
            if not self._stopped:
                self._pending = ((panel.copy(), width), timestamp, game_second)
                self._condition.notify()

    def _run(self):
        try:
            reader = self._reader_factory()
            detector = CradleOfDeathPhaseDetector()
            while True:
                with self._condition:
                    self._condition.wait_for(lambda: self._stopped or self._pending is not None)
                    if self._stopped:
                        return
                    item, timestamp, game_second = self._pending
                    self._pending = None
                remaining = reader.update_panel(item, timestamp)
                if remaining is not None:
                    detector.update(remaining, game_second)
                    for event in detector.consume_events():
                        self._events.put(event)
        except Exception:
            self.logger.exception("死亡摇篮倒计时识别已停止，数据库时间线继续运行。")
        finally:
            with self._condition:
                self._stopped = True
                self._pending = None

    def consume_phases(self):
        """Qt thread. Apply OCR events before predicting either kind of wave."""
        while True:
            try:
                event = self._events.get_nowait()
            except Empty:
                break
            self.waves.on_phase_started(event["phase"], event["phase_start_game_second"])

    def update(self, game_second, enemy_race):
        self.consume_phases()
        return self.refresh_alerts(game_second, enemy_race)

    def refresh_alerts(self, game_second, enemy_race):
        self.waves.update(game_second, True, enemy_race)
        return self.waves.get_next_wave_remaining_seconds(game_second)

    def shutdown(self):
        with self._condition:
            self._stopped = True
            self._pending = None
            self._condition.notify()
        if self._thread.is_alive():
            self._thread.join(timeout=1)
        self.waves.reset()
