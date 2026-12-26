"""Main-thread placement only. Alert lifetime, sound and timers belong to producers."""
from src import config
from src.presentation_modules.alert_layout import Row, arrange, legacy_positions, normalize
from src.utils.window_utils import get_sc2_window_geometry


def bind_alert(owner, presenter, source, identity="", slot=0):
    """Keep standalone notifiers usable without the application runtime."""
    controller = getattr(owner, "alert_layout", None)
    if not isinstance(controller, AlertLayoutController):
        return False
    presenter.alert_placement = (controller, source, identity, slot)
    return True


class AlertLayoutController:
    def __init__(self, geometry=get_sc2_window_geometry):
        self.geometry = geometry
        self.closed = False
        self._active = {}
        self._client = None
        self.reload()

    def reload(self):
        self.layout = normalize(config.ALERT_LAYOUT)
        self.legacy = legacy_positions(vars(config))
        self.refresh(force=True)

    def upsert(self, presenter, source, identity, slot, size):
        if self.closed:
            return False
        row = Row(source, identity, *size, slot)
        old = self._active.get(row.key)
        self._active[row.key] = (row, presenter)
        self.refresh(force=old != (row, presenter))
        if self._client is None:
            self.remove(presenter, source, identity)
            presenter.hide()
            return False
        return True

    def remove(self, presenter, source, identity):
        entry = self._active.get((source, identity))
        if entry and entry[1] is presenter:
            del self._active[source, identity]
            self.refresh(force=True)

    def refresh(self, force=False):
        if self.closed or not self._active:
            return
        client = self.geometry()
        if not client or min(client[2:]) <= 0:
            self._client = None
            self.reset()
            return
        if not force and client == self._client:
            return
        self._client = client
        _, rects = arrange((entry[0] for entry in self._active.values()),
                           self.layout, self.legacy, client[2:])
        for key, (x, y, _, _) in rects.items():
            presenter = self._active[key][1]
            point = (client[0] + x, client[1] + y)
            if (presenter.x(), presenter.y()) != point:
                presenter.move(*point)

    def reset(self):
        active, self._active = self._active, {}
        self._client = None
        for _, presenter in active.values():
            presenter.hide()

    def shutdown(self):
        self.closed = True
        self.reset()
