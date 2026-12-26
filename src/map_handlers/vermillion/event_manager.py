"""Game-time reminders for static DAO events and one live forecast."""

from src import config


class VermillionEventManager:
    def __init__(self, state, toast, attention_units):
        self.state = state
        self.toast = toast
        self.attention_units = attention_units
        self._active = set()
        self._warned = set()
        self._opened = set()
        self._last = None

    def reset(self):
        for key in self._active:
            self.toast.remove_alert(key)
        self._active.clear()
        self._warned.clear()
        self._opened.clear()
        self._last = None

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

        key = f"map_event_tvp_{wave}"
        metadata = schedule.waves.get(wave)
        if 0 < snap.remaining <= config.MAP_ALERT_SECONDS and wave not in self._opened:
            message = f"{snap.remaining:02d}秒后进入第{wave}波窗口" + self._details(metadata)
            alerts[key] = (snap.remaining, message, metadata.sound if metadata else None)
        elif 0 <= now - snap.window_start < 3:
            if wave not in self._opened:
                self._opened.add(wave)
                message = f"第{wave}波随时可能出现" + self._details(metadata)
                alerts[key] = (None, message, None)
            elif key in self._active:
                # Keep the brief notice without republishing on every tick.
                alerts[key] = None

        for obsolete in self._active.difference(alerts):
            self.toast.remove_alert(obsolete)
        self._active = set(alerts)
        for identity, payload in alerts.items():
            if payload is None:
                continue
            remaining, message, sound = payload
            if identity in self._warned:
                sound = None
            self.toast.show_map_countdown_alert(identity, remaining, message, True, sound)
            # A missing SC2 window can prevent ToastManager from presenting
            # anything. Only remember a warning it actually submitted.
            warning = getattr(self.toast, "warning_flash_states", {}).get(identity)
            if warning and warning.get("sound_played"):
                self._warned.add(identity)
