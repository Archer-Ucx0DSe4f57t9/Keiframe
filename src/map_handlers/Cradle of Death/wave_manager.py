from dataclasses import asdict, dataclass

from src.map_handlers.storm_heroes import Wave


@dataclass
class CradleOfDeathWaveState:
    phase: int
    wave_index: int
    phase_start_game_second: int
    target_game_second: int
    army_strength: str
    alert_id: str
    status: str


class CradleOfDeathWaveManager:
    EVENT_NAME = "偷车波次"

    STATUS_PENDING = "pending"
    STATUS_ALERTING = "alerting"
    STATUS_COMPLETED = "completed"
    STATUS_CANCELLED_BY_NEXT_PHASE = "cancelled_by_next_phase"

    ALERT_LEAD_SECONDS = 30
    ATTENTION_UNITS = {
        "Protoss": {"t3": "航母"},
        "Terran": {"t2": "凤凰", "t3": "雷神"},
        "Zerg": {"t2": "辊机", "t3": "雷兽"},
    }

    PHASE_WAVES = {
        1: ((188, "t1"), (308, "t1")),
        2: ((125, "t1"), (185, "t2"), (305, "t2")),
        3: ((155, "t3"), (215, "t3"), (275, "t3")),
    }

    def __init__(self, toast_manager, logger=None):
        self.toast_manager = toast_manager
        self.logger = logger
        self._wave_states = []
        self._hero_predictions = {}
        self._current_phase = None
        self._last_processed_game_second = None

    def on_phase_started(self, phase, phase_start_game_second):
        phase = int(phase)
        phase_start_game_second = int(phase_start_game_second)

        if self._current_phase == phase:
            return

        self._cancel_unfinished_previous_phase_waves(phase, phase_start_game_second)
        self._current_phase = phase
        self._last_processed_game_second = None

        if phase not in self.PHASE_WAVES:
            self._log_debug(f"未知的死亡摇篮偷车阶段: {phase}")
            return

        existing_alert_ids = {wave.alert_id for wave in self._wave_states}
        for wave_index, (offset_seconds, army_strength) in enumerate(self.PHASE_WAVES[phase], start=1):
            alert_id = self._build_alert_id(phase, wave_index)
            if alert_id in existing_alert_ids:
                continue

            self._wave_states.append(
                CradleOfDeathWaveState(
                    phase=phase,
                    wave_index=wave_index,
                    phase_start_game_second=phase_start_game_second,
                    target_game_second=phase_start_game_second + offset_seconds,
                    army_strength=army_strength,
                    alert_id=alert_id,
                    status=self.STATUS_PENDING,
                )
            )

    def storm_waves(self):
        return tuple(
            Wave(wave.target_game_second, wave.alert_id, 1)
            for wave in self._wave_states
            if wave.status != self.STATUS_CANCELLED_BY_NEXT_PHASE
        )

    def set_hero_predictions(self, predictions):
        if predictions != self._hero_predictions:
            self._hero_predictions = predictions
            self._last_processed_game_second = None

    def update(self, current_game_seconds, is_in_game, enemy_race=None):
        current_game_second = int(current_game_seconds)
        if current_game_second == self._last_processed_game_second:
            return

        self._last_processed_game_second = current_game_second

        for wave in self._wave_states:
            if wave.status in (self.STATUS_COMPLETED, self.STATUS_CANCELLED_BY_NEXT_PHASE):
                continue

            time_diff = wave.target_game_second - current_game_second
            if time_diff <= 0:
                self._remove_alert(wave.alert_id)
                wave.status = self.STATUS_COMPLETED
                continue

            if time_diff <= self.ALERT_LEAD_SECONDS:
                wave.status = self.STATUS_ALERTING
                self.toast_manager.show_map_countdown_alert(
                    wave.alert_id,
                    time_diff,
                    self._build_message(time_diff, wave, enemy_race),
                    is_in_game,
                    "Default.mp3",
                )

    def get_next_wave_remaining_seconds(self, current_game_second):
        """Return the time to the next active wave, including the pre-Toast interval."""
        now = int(current_game_second)
        return min((
            wave.target_game_second - now
            for wave in self._wave_states
            if wave.phase == self._current_phase
            and wave.status in (self.STATUS_PENDING, self.STATUS_ALERTING)
            and wave.target_game_second > now
        ), default=None)

    def reset(self):
        self.clear_all_alerts()
        self._wave_states.clear()
        self._hero_predictions = {}
        self._current_phase = None
        self._last_processed_game_second = None

    def clear_all_alerts(self):
        for wave in self._wave_states:
            self._remove_alert(wave.alert_id)

    def get_wave_states(self):
        return [asdict(wave) for wave in self._wave_states]

    def _cancel_unfinished_previous_phase_waves(self, new_phase, start):
        for wave in self._wave_states:
            if wave.phase == new_phase or wave.status == self.STATUS_CANCELLED_BY_NEXT_PHASE:
                continue
            # OCR confirmation arrives after the actual jump. A completed toast can
            # have crossed the boundary, or a pending wave may already have fired.
            if wave.status == self.STATUS_ALERTING:
                self._remove_alert(wave.alert_id)
            wave.status = (self.STATUS_COMPLETED if wave.target_game_second < start
                           else self.STATUS_CANCELLED_BY_NEXT_PHASE)

    def _remove_alert(self, alert_id):
        if hasattr(self.toast_manager, "has_alert") and not self.toast_manager.has_alert(alert_id):
            return

        self.toast_manager.remove_alert(alert_id)

    def _build_alert_id(self, phase, wave_index):
        return f"cradle_of_death_phase_{phase}_wave_{wave_index}"

    def _build_message(self, time_diff, wave, enemy_race):
        minutes, seconds = divmod(wave.target_game_second, 60)
        message = f"{time_diff:02d}秒后  {minutes:02d}:{seconds:02d}\t{self.EVENT_NAME}\t{wave.army_strength}"
        if wave.alert_id in self._hero_predictions:
            message += f"  风暴预计: {self._hero_predictions[wave.alert_id] or '无'}"
        unit = self.ATTENTION_UNITS.get(enemy_race, {}).get(wave.army_strength)
        return f"{message} 注意单位: {unit}" if unit else message

    def _log_debug(self, message):
        if self.logger and hasattr(self.logger, "debug"):
            self.logger.debug(message)
