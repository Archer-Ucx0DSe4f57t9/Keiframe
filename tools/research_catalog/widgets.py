"""Shared controls for single-frame and batch entry."""

import re

import cv2
from PyQt5 import QtGui, QtWidgets as qt


def pixmap(image):
    rgb = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
    height, width = rgb.shape[:2]
    return QtGui.QPixmap.fromImage(QtGui.QImage(
        rgb.data, width, height, rgb.strides[0], QtGui.QImage.Format_RGB888
    ).copy())


def seconds_box(value):
    widget = qt.QSpinBox()
    widget.setRange(1, 86400)
    widget.setValue(value)
    return widget


def repeatable(name):
    return bool(re.fullmatch(r"(攻击|防御|护盾)\s*[1-5]\s*级", name))


def filter_presets(rows):
    """Keep the current selection available to its owner."""
    used = {name for picker, name, checked in rows if checked and not repeatable(name)}
    for picker, name, checked in rows:
        excluded = used - {name} if checked else used
        if excluded != picker.excluded:
            picker.excluded = excluded
            _populate(picker)


def fill_presets(picker, presets, hint):
    picker.presets = presets
    picker.hint = hint
    picker.excluded = set()
    picker.setEnabled(bool(presets))
    _populate(picker)
    picker.view().setMinimumWidth(picker.view().sizeHintForColumn(0) + 36)


def _populate(picker):
    picker.clear()
    picker.addItem(picker.hint)
    for name, seconds in picker.presets.items():
        if name not in picker.excluded:
            picker.addItem(f"{name}　{seconds} 秒", (name, seconds))
