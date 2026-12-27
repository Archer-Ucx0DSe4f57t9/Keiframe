"""Qt-thread owner of the map session. Image work stays on the minimap worker."""

from src.map_handlers.vermillion.event_manager import VermillionEventManager
from src.map_handlers.vermillion.minimap_ping_tracker import MinimapPingTracker
from src.map_handlers.vermillion.observations import WaveStatus
from src.map_handlers.vermillion.predictor import VermillionWavePredictor
from src.map_handlers.vermillion.timeline import MAP_NAME, Schedule, VermillionTimeline
from src.utils.logging_util import get_logger


logger = get_logger(__name__)


class VermillionMapHandler:
    def __init__(self, window, tracker=None):
        self.state = window.game_state
        self.tracker = tracker if tracker is not None else MinimapPingTracker()
        self.predictor = VermillionWavePredictor()
        self.timeline = VermillionTimeline(window.table_area, window.countdown_label)
        self.events = VermillionEventManager(
            self.state, window.toast_manager, window.map_event_manager._get_attention_units
        )
        self.game_id = None
        self.monitor = None
        self.snapshot = None
        self._last_second = None
        self._pending = []
        self._closed = False

    def bind(self, schedule):
        self.schedule = schedule
        self.timeline.bind(schedule)
        self.tick(force=True)

    def start(self):
        state = self.state
        if (self._closed or state.app_closing or not state.is_in_game
                or state.current_selected_map != MAP_NAME or state.current_game_id is None):
            if self.monitor is not None:
                self.reset()
            return False
        if self.game_id is not None and state.current_game_id != self.game_id:
            self.reset()
        if state.game_time is None:
            return False
        if self.monitor is None:
            self.game_id = state.current_game_id
            self.monitor = self.tracker.start_continuous_monitor(self.game_id)
        return True

    def tick(self, force=False, *, manual=False):
        if manual and (self.snapshot is None or self.game_id != self.state.current_game_id):
            return
        if not self.start():
            return
        second = self.state.game_time
        if second is None:
            return
        now = int(second)
        if now < 0 or (self._last_second is not None and now < self._last_second):
            return

        # Capture may already be a poll ahead of this UI tick. Never rewrite
        # a first sighting's timestamp or submit a future confirmation.
        for obs in self.tracker.drain_observations(self.monitor):
            if obs.session_id == self.monitor:
                candidate = self.tracker.geometry.candidate(obs)
                if candidate is not None:
                    self._pending.append(candidate)
        ready = [e for e in self._pending if e.confirmed_at <= now]
        self._pending = [e for e in self._pending if e.confirmed_at > now]
        if not force and not manual and not ready and self._last_second == now:
            return
        if self.state.current_game_id != self.game_id:
            self.reset()
            return
        previous = self.snapshot
        self.snapshot = self.predictor.advance(now, ready)
        if manual and previous is not None and previous.next_wave == self.snapshot.next_wave:
            self.snapshot = self.predictor.confirm_manual()
        if previous is not None and previous.next_wave < self.snapshot.next_wave:
            row = self.snapshot.rows[previous.next_wave - 1]
            if row.status == WaveStatus.UNCONFIRMED:
                logger.warning("TVP wave=%s unconfirmed window=%s-%s deadline=%s %s",
                               row.wave_id, previous.window_start, previous.window_end,
                               previous.confirm_deadline,
                               self.tracker.diagnostics(previous.window_start, previous.confirm_deadline))
        self._last_second = now
        self.timeline.render(self.snapshot, now)
        self.events.update_events(now, self.snapshot, self.schedule)

    def reset(self):
        self.monitor = self.game_id = self._last_second = self.snapshot = None
        self.tracker.reset()
        self._pending.clear()
        self.predictor.reset()
        self.events.reset()
        self.timeline.restore()

    def shutdown(self):
        if not self._closed:
            self._closed = True
            self.reset()


def prepare_selection(window, name):
    """Return True only for a reload whose alerts should survive."""
    handler = getattr(window, "vermillion_handler", None)
    if handler is None:
        return False
    if name == MAP_NAME and handler.game_id == window.game_state.current_game_id:
        handler.timeline.restore()
        return True
    handler.shutdown()
    window.vermillion_handler = None
    return False


def bind_schedule(window, rows):
    try:
        schedule = Schedule.parse(rows)
    except (KeyError, TypeError, ValueError):
        schedule = None
    handler = getattr(window, "vermillion_handler", None)
    if schedule is None:
        if handler is not None:
            handler.shutdown()
            window.vermillion_handler = None
        if not getattr(window, "_tvp_fallback_logged", False):
            logger.warning("熔火危机波次记录无法唯一识别，保留原时间表")
            window._tvp_fallback_logged = True
        return
    if handler is None:
        handler = VermillionMapHandler(window)
        window.vermillion_handler = handler
    handler.bind(schedule)
