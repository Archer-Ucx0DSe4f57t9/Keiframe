from PyQt5.QtCore import QLibraryInfo, QTranslator, Qt
from PyQt5.QtWidgets import (
    QApplication, QDialog, QDialogButtonBox, QFileDialog, QLabel, QPlainTextEdit, QVBoxLayout,
)

from src.settings_window.dpi_scaling import scale_px
from src.settings_window.title_bar import AeroTitleBar


CONFIG_LABELS = {"map": "地图配置", "mutator": "突变因子"}


class _ExcelTranslator(QTranslator):
    # PyQt5 的 qt_zh_CN 中部分标准按钮仍使用旧的翻译上下文。
    def translate(self, context, source, disambiguation=None, n=-1):
        if context == "QFileDialog" and source == "File Folder":
            return "文件夹"
        if context == "QPlatformTheme":
            label = {
                "OK": "确定", "Cancel": "取消", "Open": "打开", "Save": "保存",
                "&Yes": "是", "&No": "否", "Yes": "是", "No": "否",
            }.get(source)
            if label:
                return label
        return super().translate(context, source, disambiguation, n) or None


def _style_dialog(dialog, title, scale):
    dialog.setObjectName("excelDialog")
    dialog.setWindowTitle(title)
    dialog.setWindowFlags(Qt.Dialog | Qt.FramelessWindowHint)
    bar = AeroTitleBar(dialog, title)
    bar.apply_dpi_scale(scale)
    bar.close_btn.setAutoDefault(False)
    dialog.layout().setMenuBar(bar)
    margin = scale_px(16, scale)
    dialog.layout().setContentsMargins(margin, margin, margin, margin)


def choose_excel(parent, config_type, *, save=False):
    label = CONFIG_LABELS[config_type]
    translator = _ExcelTranslator()
    translator.load("qt_zh_CN", QLibraryInfo.location(QLibraryInfo.TranslationsPath))
    QApplication.installTranslator(translator)
    try:
        dialog = QFileDialog(parent)
        dialog.setOption(QFileDialog.DontUseNativeDialog)
        dialog.setAcceptMode(QFileDialog.AcceptSave if save else QFileDialog.AcceptOpen)
        dialog.setFileMode(QFileDialog.AnyFile if save else QFileDialog.ExistingFile)
        dialog.setLabelText(QFileDialog.LookIn, "保存位置：" if save else "查找范围：")
        dialog.setLabelText(QFileDialog.FileName, "文件名：")
        dialog.setLabelText(QFileDialog.FileType, "文件类型：")
        dialog.setLabelText(QFileDialog.Accept, "保存" if save else "打开")
        dialog.setLabelText(QFileDialog.Reject, "取消")
        dialog.setNameFilter("Excel 工作簿 (*.xlsx)")
        dialog.setDefaultSuffix("xlsx")
        if save:
            dialog.selectFile(f"{label}.xlsx")
        title = ("导出" if save else "导入") + label
        _style_dialog(dialog, title, parent._dpi_scale)
        dialog.setSizeGripEnabled(True)
        dialog.resize(scale_px(760, parent._dpi_scale), scale_px(480, parent._dpi_scale))
        try:
            if dialog.exec_() == QDialog.Accepted:
                return dialog.selectedFiles()[0]
            return ""
        finally:
            dialog.deleteLater()
    finally:
        QApplication.removeTranslator(translator)


def excel_message(parent, title, message, *, confirm=False):
    dialog = QDialog(parent)
    layout = QVBoxLayout(dialog)
    _style_dialog(dialog, title, parent._dpi_scale)
    if len(message) > 300 or message.count("\n") > 6:
        text = QPlainTextEdit()
        text.setReadOnly(True)
        text.setPlainText(message)
        dialog.resize(scale_px(560, parent._dpi_scale), scale_px(360, parent._dpi_scale))
    else:
        text = QLabel()
        text.setTextFormat(Qt.PlainText)
        text.setText(message)
        text.setWordWrap(True)
        text.setTextInteractionFlags(Qt.TextSelectableByMouse)
    text.setMinimumWidth(scale_px(360, parent._dpi_scale))
    layout.addWidget(text)
    buttons = QDialogButtonBox()
    action = buttons.addButton("继续导入" if confirm else "确定", QDialogButtonBox.AcceptRole)
    action.setObjectName("accentButton")
    if confirm:
        cancel = buttons.addButton("取消", QDialogButtonBox.RejectRole)
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    if confirm:
        action.setAutoDefault(False)
        cancel.setDefault(True)
        cancel.setFocus()
    try:
        return dialog.exec_() == QDialog.Accepted
    finally:
        dialog.deleteLater()
