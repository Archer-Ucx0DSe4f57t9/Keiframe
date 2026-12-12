"""Offline, sequential replay of a full 16:9 SC2 client recording."""

import argparse
from pathlib import Path
import sys

import cv2
import numpy as np

from src.db.research_icon_catalog import ResearchCatalog
from src.event_managers_and_notifiers.research_tracker import ResearchTracker
from src.game_readers.research_queue_icons import normalize_client
from src.game_readers.research_queue_reader import ResearchQueueReader


class HudClock:
    """Count visible HUD second transitions in a continuous, uncut recording."""

    def __init__(self):
        self.second = 0
        self.previous = None

    def read(self, normalized):
        digits = normalized[783:795, 264:316].max(axis=2) > 75
        if self.previous is None:
            self.previous = digits
        elif np.count_nonzero(digits != self.previous) > 10:
            self.second += 1
            self.previous = digits
        return self.second


class Replay:
    def __init__(self, video, entries):
        self.reader = ResearchQueueReader(entries)
        self.tracker = ResearchTracker()
        self.capture = cv2.VideoCapture(str(video))
        self.fps = self.capture.get(cv2.CAP_PROP_FPS)
        if not self.capture.isOpened() or self.fps <= 0:
            self.close()
            raise ValueError(f"无法读取录像：{video}")
        self.clock = HudClock()

    def step(self):
        ok, frame = self.capture.read()
        if not ok:
            return None
        normalized = normalize_client(frame)
        second = self.clock.read(normalized)
        active = self.tracker.update(second, self.reader.read(normalized))
        return normalized, second, active

    def close(self):
        self.capture.release()
        self.tracker.reset()


def main():
    parser = argparse.ArgumentParser(description="用独立科技覆盖层回放录像；不连接 SC2")
    parser.add_argument("video", type=Path)
    parser.add_argument("catalog", type=Path)
    args = parser.parse_args()
    if not args.catalog.is_file():
        parser.error("图库不存在，请选择已录入的 .sc2icons 文件")
    from src.utils.windows_dpi import configure_process_dpi, configure_qt_fixed_pixel_environment
    configure_qt_fixed_pixel_environment()
    configure_process_dpi()
    from PyQt5.QtCore import QObject, QPoint, QThread, QTimer, Qt, pyqtSignal, pyqtSlot
    from PyQt5.QtGui import QFont, QImage, QPixmap
    from PyQt5.QtWidgets import QApplication, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget
    from src.presentation_modules.research_overlay import ActiveResearch, ResearchOverlay
    from src.utils.font_uitils import load_first_font_family_from_category_dir

    class Decoder(QObject):
        ready = pyqtSignal(object)
        failed = pyqtSignal(str)

        @pyqtSlot()
        def decode(self):
            try:
                packet = replay.step()
                if packet is not None:
                    frame, second, active = packet
                    rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                    image = QImage(rgb.data, 1920, 1080, rgb.strides[0], QImage.Format_RGB888).copy()
                    packet = image, second, active
                self.ready.emit(packet)
            except Exception as error:
                self.failed.emit(str(error))

    class Viewer(QWidget):
        decode_next = pyqtSignal()

        def __init__(self):
            super().__init__()
            self.setWindowTitle(f"科技识别回放 · {args.video.name}")
            layout = QVBoxLayout(self)
            self.screen = QLabel()
            self.screen.setAlignment(Qt.AlignCenter)
            self.screen.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
            layout.addWidget(self.screen, 1)
            self.status = QLabel()
            layout.addWidget(self.status)
            self.pause = QPushButton("暂停")
            self.pause.setCheckable(True)
            self.pause.toggled.connect(self.toggle)
            layout.addWidget(self.pause)
            self.overlay = ResearchOverlay(self)
            self.packet = None
            self.closing = self.busy = False
            self.thread = QThread(self)
            self.decoder = Decoder()
            self.decoder.moveToThread(self.thread)
            self.decode_next.connect(self.decoder.decode)
            self.decoder.ready.connect(self.present)
            self.decoder.failed.connect(self.fail)
            self.thread.finished.connect(self.decoder.deleteLater)
            self.thread.start()
            self.timer = QTimer(self)
            self.timer.timeout.connect(self.request)
            self.timer.start(max(1, round(1000 / replay.fps)))
            self.resize(1280, 770)

        def request(self):
            if not self.busy and not self.closing:
                self.busy = True
                self.decode_next.emit()

        def toggle(self, paused):
            self.pause.setText("继续" if paused else "暂停")
            if paused:
                self.timer.stop()
            else:
                self.timer.start()

        def fail(self, message):
            self.timer.stop()
            self.pause.setEnabled(False)
            self.overlay.reset()
            self.packet = None
            self.status.setText(message)

        def present(self, packet):
            self.busy = False
            if self.closing:
                return
            if packet is None:
                self.fail("回放结束")
                return
            image, second, active = packet
            self.packet = QPixmap.fromImage(image), second, [
                ActiveResearch(entry.png, end) for entry, end in active
            ]
            self.status.setText(f"游戏已过 {second} 秒　" + "　".join(
                f"{entry.building}：{entry.name}" for entry, end in active))
            self.render_packet()

        def render_packet(self):
            if not self.packet or self.closing:
                return
            source, second, items = self.packet
            scaled = source.scaled(self.screen.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation)
            self.screen.setPixmap(scaled)
            origin = self.screen.mapToGlobal(QPoint((self.screen.width() - scaled.width()) // 2,
                                                     (self.screen.height() - scaled.height()) // 2))
            rect = (origin.x(), origin.y(), scaled.width(), scaled.height())
            self.overlay.set_snapshot(rect if not self.isMinimized() else None, second, items)

        def resizeEvent(self, event):
            self.render_packet()

        def moveEvent(self, event):
            self.render_packet()

        def closeEvent(self, event):
            self.closing = True
            self.timer.stop()
            self.thread.quit()
            self.thread.wait()
            self.overlay.shutdown()
            super().closeEvent(event)

    QApplication.setAttribute(Qt.AA_DisableHighDpiScaling)
    app = QApplication(sys.argv[:1])
    family, _ = load_first_font_family_from_category_dir("primary")
    if family:
        app.setFont(QFont(family))
    replay = Replay(args.video, ResearchCatalog.read_entries(args.catalog))
    viewer = None
    try:
        viewer = Viewer()
        viewer.show()
        return app.exec_()
    finally:
        if viewer is not None:
            viewer.close()
        replay.close()


if __name__ == "__main__":
    sys.exit(main())
