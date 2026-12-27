"""Game-time reminders for static DAO events and one live forecast."""

from src import config
from src.map_handlers.vermillion.observations import DisplayState, WaveStatus
from src.map_handlers.vermillion.wave_text import wave_hint


class VermillionEventManager:
    def __init__(self, state, toast, attention_units):
        self.state = state
        self.toast = toast
        self.attention_units = attention_units
        self._active = {}
        self._warned = set()
        self._processed_rows = 0
        self._confirmed_until = {}
        self._waiting_wave = None
        self._waiting_since = None
        self._last = None

    def reset(self):
        for key in self._active:
            self.toast.remove_alert(key)
        self._active.clear()
        self._warned.clear()
        self._processed_rows = 0
        self._confirmed_until.clear()
        self._waiting_wave = None
        self._waiting_since = None
        self._last = None

    def _show_waiting(self, wave, now):
        # 中途进入也从第一次提示计时。同波重载、文案变化或提示到期都不重新计时。
        if wave != self._waiting_wave:
            self._waiting_wave = wave
            self._waiting_since = now
        return config.VERMILLION_WAIT_PERSISTENT or now - self._waiting_since < config.VERMILLION_WAIT_SECONDS

    def _details(self, event):
        if event is None:
            return ""
        details = f"　{event.army}" if event.army else ""
        if event.hero and "HeroesFromtheStorm" in (self.state.active_mutators or ()):
            details += f"　风暴: {event.hero}"
        if event.army:
            units = self.attention_units(event.army)
            if units:
                details += f" 注意单位: {units}"
        return details

    def _update_confirmations(self, now, rows, schedule, alerts):
        # 按确认时的游戏秒计时。补充分兵信息或同图重载不会重播历史波次。
        new_rows = rows[self._processed_rows:]
        self._processed_rows = len(rows)
        if not config.VERMILLION_WAIT_PERSISTENT or config.VERMILLION_WAIT_SECONDS <= 0:
            self._confirmed_until.clear()
            return
        for row in new_rows:
            if row.status == WaveStatus.CONFIRMED:
                self._confirmed_until[row.wave_id] = now + config.VERMILLION_WAIT_SECONDS

        for wave, deadline in list(self._confirmed_until.items()):
            if now >= deadline:
                del self._confirmed_until[wave]
                continue
            message = f"{wave_hint(wave).detail}｜已发现第{wave}波" + self._details(schedule.waves.get(wave))
            alerts[f"map_event_tvp_{wave}"] = (None, message, None)

    def update_events(self, now, snap, schedule):
        wave = snap.next_wave
        revision = (now, wave, snap.window_start)
        if revision == self._last:
            return
        self._last = revision

        alerts = {}
        for index, event in schedule.static.items():
            remaining = event.second - now
            if 0 < remaining <= config.MAP_ALERT_SECONDS:
                message = f"{remaining:02d}秒后{event.label}\t{event.text}" + self._details(event)
                alerts[f"map_event_tvp_static_{index}"] = (remaining, message, event.sound)

        self._update_confirmations(now, snap.rows, schedule, alerts)
        key = f"map_event_tvp_{wave}"
        metadata = schedule.waves.get(wave)
        if snap.display_state == DisplayState.WAITING and self._show_waiting(wave, now):
            message = f"{wave_hint(wave).detail}｜第{wave}波随时可能出现" + self._details(metadata)
            alerts[key] = (None, message, None)
        elif 0 < snap.remaining <= config.MAP_ALERT_SECONDS:
            message = (f"{wave_hint(wave).detail}｜{snap.remaining:02d}秒后进入第{wave}波窗口"
                       + self._details(metadata))
            alerts[key] = (snap.remaining, message, metadata.sound if metadata else None)
        previous = self._active
        for obsolete in previous.keys() - alerts.keys():
            self.toast.remove_alert(obsolete)
        self._active = alerts
        for identity, payload in alerts.items():
            remaining, message, sound = payload
            if remaining is None and previous.get(identity) == payload and self.toast.is_alert_visible(identity):
                continue
            if identity in self._warned:
                sound = None
            self.toast.show_map_countdown_alert(identity, remaining, message, True, sound)
            # A missing SC2 window can prevent ToastManager from presenting
            # anything. Only remember a warning it actually submitted.
            warning = getattr(self.toast, "warning_flash_states", {}).get(identity)
            if warning and warning.get("sound_played"):
                self._warned.add(identity)
