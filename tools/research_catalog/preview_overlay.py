"""Standalone visual check: python -m tools.research_catalog.preview_overlay [icon.png ...]"""

import argparse
from pathlib import Path
import sys

from src.utils.windows_dpi import configure_process_dpi, configure_qt_fixed_pixel_environment


def main():
    parser = argparse.ArgumentParser(description="科技倒计时覆盖层预览（不连接游戏）")
    parser.add_argument("icons", nargs="*", type=Path, help="用于预览的 PNG 图标")
    args = parser.parse_args()
    configure_qt_fixed_pixel_environment()
    configure_process_dpi()
    from PyQt5.QtCore import QPoint, Qt, QTimer
    from PyQt5.QtWidgets import QApplication, QLabel, QPushButton, QVBoxLayout, QWidget
    from src.presentation_modules.research_overlay import ActiveResearch, ResearchOverlay
    from src.utils.fileutil import get_resources_dir

    QApplication.setAttribute(Qt.AA_DisableHighDpiScaling)
    application = QApplication(sys.argv[:1])
    if args.icons:
        paths = args.icons
    else:
        directory = Path(get_resources_dir()) / "icons" / "mutators"
        paths = [directory / name for name in ("BoomBots.png", "KillBots.png")]
    try:
        items = [ActiveResearch(path.read_bytes(), 60 if index % 2 == 0 else 10)
                 for index, path in enumerate(paths)]
    except OSError as error:
        parser.error(str(error))

    class Preview(QWidget):
        def __init__(self):
            super().__init__()
            self.setWindowTitle("科技覆盖层预览 · 拖动或最大化窗口检查定位")
            self.overlay = ResearchOverlay(self)
            self.second = 0
            self.timer = QTimer(self)
            self.timer.setInterval(1000)
            self.timer.timeout.connect(self.tick)
            layout = QVBoxLayout(self)
            layout.setAlignment(Qt.AlignCenter)
            self.clock = QLabel()
            layout.addWidget(self.clock)
            pause = QPushButton("暂停 / 继续")
            pause.clicked.connect(self.toggle)
            layout.addWidget(pause)
            restart = QPushButton("重新开始")
            restart.clicked.connect(self.restart)
            layout.addWidget(restart)
            self.resize(1280, 720)
            self.timer.start()

        def refresh(self):
            origin = self.mapToGlobal(QPoint(0, 0))
            rect = (origin.x(), origin.y(), self.width(), self.height())
            self.clock.setText(f"模拟游戏时间：{self.second} 秒")
            self.overlay.set_snapshot(rect if self.isVisible() and not self.isMinimized() else None,
                                      self.second, items)

        def tick(self):
            self.second += 1
            self.refresh()

        def toggle(self):
            if self.timer.isActive():
                self.timer.stop()
            else:
                self.timer.start()

        def restart(self):
            self.second = 0
            self.refresh()

        def moveEvent(self, event):
            self.refresh()

        def resizeEvent(self, event):
            self.refresh()

        def showEvent(self, event):
            self.refresh()

        def hideEvent(self, event):
            self.overlay.reset()

        def closeEvent(self, event):
            self.timer.stop()
            self.overlay.shutdown()
            super().closeEvent(event)

    preview = Preview()
    preview.show()
    return application.exec_()


if __name__ == "__main__":
    sys.exit(main())
