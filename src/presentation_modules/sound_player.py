import os
import time
from collections import Counter, deque
from functools import partial
from threading import Lock
from typing import List, Optional

from PyQt5.QtCore import QObject, Qt, QUrl, pyqtSignal, pyqtSlot
from PyQt5.QtMultimedia import QMediaContent, QMediaPlayer

from src import config
from src.utils.fileutil import get_resources_dir
from src.utils.logging_util import get_logger

logger = get_logger(__name__)


class SoundManager(QObject):
    """任意线程可提交请求，播放器和生命周期操作归 Qt 主线程。"""

    _wake = pyqtSignal()
    _finished = pyqtSignal(object, bool)

    def __init__(self, search_paths: Optional[List[str]] = None, parent=None):
        super().__init__(parent)
        self.cooldown_seconds = float(config.ALERT_SOUND_COOLDOWN)
        self.volume = float(min(config.ALERT_SOUND_VOLUME / 100, 1.0))
        self.search_paths = list(search_paths) if search_paths else self._default_search_paths()
        self._lock = Lock()
        self._queue = deque()
        self._pending = Counter()  # 包括已出队但尚未进入 PlayingState 的请求
        self._last_played = {}
        self._generation = 0
        self._closed = False
        self._player = None
        self._active = None
        self._started = False
        self._connections = []
        self._wake.connect(self._play_next, Qt.QueuedConnection)
        # setMedia/play 也可能同步报错，等调用栈返回后再切换媒体。
        self._finished.connect(self._finish, Qt.QueuedConnection)

    def _default_search_paths(self) -> List[str]:
        """
        默认搜索路径（按顺序）：
          1) 上级目录的 Sounds（相对于本模块文件）
          2) 项目资源目录下的 Sounds （如果有 fileutil.get_resources_dir）
          3) 当前工作目录的 Sounds
        """
        paths = []
        # 1) 上级目录的 Sounds（相对于本模块文件）
        try:
            paths.append(os.path.join(get_resources_dir(), 'sounds'))
        except Exception:
            pass

        # 3) 当前工作目录的 Sounds
        paths.append(get_resources_dir('sounds'))

        # 还可以按需在此处添加更多路径
        return paths

    def find_sound_file(self, filename: str) -> Optional[str]:
        """在 self.search_paths 中按顺序寻找 filename，返回绝对路径或 None。"""
        if not filename:
            return None
        for d in self.search_paths:
            if not d:
                continue
            p = os.path.join(d, filename)
            if os.path.isfile(p):
                return os.path.abspath(p)
        return None

    def play(self, filename: str, force: bool = False) -> bool:
        """非阻塞提交。True 表示已入队，force 只绕过同名限制。"""
        if not filename:
            return False
        with self._lock:
            if self._closed:
                return False
            generation = self._generation

        path = self.find_sound_file(filename)
        if not path:
            logger.warning("SoundManager: sound file not found: %s", filename)
            return False

        with self._lock:
            if self._closed or generation != self._generation:
                return False
            if not force and self.cooldown_seconds > 0:
                last = self._last_played.get(filename)
                if self._pending[filename] or (
                    last is not None and time.monotonic() - last < self.cooldown_seconds
                ):
                    return False
            self._queue.append((filename, path))
            self._pending[filename] += 1
        self._wake.emit()
        return True

    @pyqtSlot()
    def _play_next(self):
        with self._lock:
            if self._closed or self._active is not None or not self._queue:
                return
            # 每次入队创建的元组本身就是唯一标识，连续播放同名文件也能区分。
            token = self._active = self._queue.popleft()
            filename, path = token
            self._started = False

        try:
            if self._player is None:
                self._player = QMediaPlayer(self)
                self._player.setVolume(int(self.volume * 100))
            player = self._player
            for signal, callback in (
                (player.stateChanged, partial(self._on_state, token, filename)),
                (player.mediaStatusChanged, partial(self._on_status, token, filename)),
                (player.error, partial(self._on_error, token, filename)),
            ):
                signal.connect(callback)
                self._connections.append((signal, callback))
            player.setMedia(QMediaContent(QUrl.fromLocalFile(path)))
            player.play()
        except Exception:
            logger.exception("SoundManager: failed to start %s", filename)
            self._finished.emit(token, True)

    def _on_state(self, token, filename, state):
        if token is self._active and not self._started and state == QMediaPlayer.PlayingState:
            self._started = True
            with self._lock:
                self._pending[filename] -= 1
                self._last_played[filename] = time.monotonic()
            logger.debug("SoundManager: playing %s", filename)

    def _on_status(self, token, filename, status):
        if status == QMediaPlayer.EndOfMedia:
            self._finished.emit(token, False)
        elif status == QMediaPlayer.InvalidMedia:
            self._on_error(token, filename, status)

    def _on_error(self, token, filename, error):
        if token is self._active:
            logger.warning("SoundManager: playback failed for %s (%s)", filename, error)
            self._finished.emit(token, True)

    @pyqtSlot(object, bool)
    def _finish(self, token, failed):
        if token is not self._active:
            return
        if not self._started:
            with self._lock:
                filename, _ = token
                self._pending[filename] -= 1
        self._release_current(dispose=failed)
        self._play_next()

    def _release_current(self, dispose):
        self._active = None
        for signal, callback in self._connections:
            signal.disconnect(callback)
        self._connections.clear()
        if dispose and self._player is not None:
            player, self._player = self._player, None
            try:
                player.stop()
            except Exception:
                logger.exception("SoundManager: failed to stop player")
            player.deleteLater()

    def _clear(self, closing):
        with self._lock:
            self._closed |= closing
            self._generation += 1
            self._queue.clear()
            self._pending.clear()
            self._last_played.clear()
        self._release_current(dispose=True)

    def reset(self):
        self._clear(closing=False)

    def shutdown(self):
        self._clear(closing=True)

    def clear_cache(self):
        self.reset()


shared_sound_manager = SoundManager()
