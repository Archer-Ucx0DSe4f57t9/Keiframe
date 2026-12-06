import os
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt5.QtCore import QObject, pyqtSignal
from PyQt5.QtMultimedia import QMediaPlayer
from PyQt5.QtWidgets import QApplication

from src.presentation_modules import sound_player


class FakePlayer(QObject):
    stateChanged = pyqtSignal(int)
    mediaStatusChanged = pyqtSignal(int)
    error = pyqtSignal(int)
    PlayingState = QMediaPlayer.PlayingState
    EndOfMedia = QMediaPlayer.EndOfMedia
    InvalidMedia = QMediaPlayer.InvalidMedia

    def __init__(self, parent):
        super().__init__(parent)
        self.running = False
        self.instances.append(self)

    def setVolume(self, volume):
        self.volume = volume

    def setMedia(self, content):
        self.name = content.canonicalUrl().fileName()

    def play(self):
        if self.name == "broken":
            raise RuntimeError("start failed")
        self.running = True
        self.history.append((self.name, threading.get_ident(),
                             sum(p.running for p in self.instances)))
        if self.name != "delayed":
            self.stateChanged.emit(self.PlayingState)

    def stop(self):
        self.running = False

    def end(self):
        self.stop()
        self.mediaStatusChanged.emit(self.EndOfMedia)


class SoundManagerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        FakePlayer.instances = []
        FakePlayer.history = []
        backend = patch.object(sound_player, "QMediaPlayer", FakePlayer)
        backend.start()
        self.addCleanup(backend.stop)
        self.manager = sound_player.SoundManager()
        self.manager.cooldown_seconds = 20
        self.manager.find_sound_file = lambda name: os.path.abspath(name)
        self.play = self.manager.play
        self.addCleanup(self.manager.shutdown)

    @property
    def player(self):
        return FakePlayer.instances[-1]

    @property
    def names(self):
        return [item[0] for item in FakePlayer.history]

    def pump(self):
        self.app.processEvents()

    def advance(self):
        self.player.end()
        self.pump()

    def test_fifo_and_duplicate_completion(self):
        for name in "ABC":
            self.assertTrue(self.play(name))
        self.pump()
        self.assertEqual(self.names, ["A"])
        self.player.end()
        self.player.end()
        self.pump()
        self.assertEqual(self.names, ["A", "B"])
        self.advance()
        self.assertEqual(self.names, list("ABC"))
        self.assertEqual(len(FakePlayer.instances), 1)

    def test_concurrent_submission(self):
        names = [str(i) for i in range(40)]
        with ThreadPoolExecutor(max_workers=8) as pool:
            self.assertTrue(all(pool.map(self.play, names)))
            self.assertEqual(sum(pool.map(self.play, ["same"] * 20)), 1)
        self.assertFalse(FakePlayer.instances)
        self.pump()
        for _ in names:
            self.advance()
        self.assertCountEqual(self.names, names + ["same"])
        for _, thread, count in FakePlayer.history:
            self.assertEqual(thread, threading.get_ident())
            self.assertEqual(count, 1)

    def test_cooldown_from_playing_state(self):
        with patch.object(sound_player.time, "monotonic") as clock:
            clock.return_value = 0
            self.play("A")
            self.play("delayed")
            self.pump()
            clock.return_value = 30
            self.assertFalse(self.play("delayed"))
            self.advance()
            self.assertFalse(self.play("delayed"))
            self.player.stateChanged.emit(FakePlayer.PlayingState)
            clock.return_value = 49
            self.assertFalse(self.play("delayed"))
            clock.return_value = 50
            self.assertTrue(self.play("delayed"))

    def test_force_and_zero_cooldown_never_interrupt(self):
        self.play("A")
        self.pump()
        self.assertFalse(self.play("A"))
        self.assertTrue(self.play("A", force=True))
        self.manager.cooldown_seconds = 0
        self.assertTrue(self.play("A"))
        self.pump()
        self.assertEqual(self.names, ["A"])
        self.advance()
        self.advance()
        self.assertEqual(self.names, ["A"] * 3)

    def test_failures_continue_once(self):
        with self.assertLogs(sound_player.logger, level="WARNING"):
            with patch.object(self.manager, "find_sound_file", return_value=None):
                self.assertFalse(self.play("missing"))
            for name in ("broken", "delayed", "C", "D"):
                self.play(name)
            self.pump()
            self.pump()
            self.player.error.emit(1)
            self.player.mediaStatusChanged.emit(FakePlayer.InvalidMedia)
            self.pump()
            self.assertEqual(self.names, ["delayed", "C"])
            self.assertTrue(self.play("delayed"))
            self.assertTrue(self.play("broken"))
            self.player.mediaStatusChanged.emit(FakePlayer.InvalidMedia)
            self.pump()
            self.assertEqual(self.names[-1], "D")

    def test_reset_ignores_stale_completion_and_clears_cooldown(self):
        self.play("A")
        self.play("B")
        self.pump()
        self.player.end()
        self.manager.reset()
        self.manager.clear_cache()
        self.assertTrue(self.play("A"))
        self.play("C")
        self.pump()
        self.assertEqual(self.names, ["A", "A"])
        self.advance()
        self.assertEqual(self.names[-1], "C")

    def test_reset_during_lookup(self):
        def lookup(name):
            self.manager.reset()
            return os.path.abspath(name)

        self.manager.find_sound_file = lookup
        self.assertFalse(self.play("A"))

    def test_shutdown_is_permanent(self):
        self.play("A")
        self.play("B")
        self.pump()
        self.manager.shutdown()
        self.manager.shutdown()
        self.manager.reset()
        self.assertFalse(self.player.running)
        self.assertFalse(self.play("C", force=True))
        self.pump()
        self.assertEqual(self.names, ["A"])


if __name__ == "__main__":
    unittest.main()
