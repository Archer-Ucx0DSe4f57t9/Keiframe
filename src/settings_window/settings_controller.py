import json
import os

from PyQt5 import sip
from PyQt5.QtWidgets import QDialog

from src import config, config_hotkeys
from src.presentation_modules.alert_layout import defaults
from src.settings_window.settings_window import SettingsWindow
from src.ui.main_window_layout import apply_table_row_height, get_control_font_size
from src.utils.fileutil import get_project_root


class SettingsController:
    """Coordinate settings loading, modal display, and immediate UI refresh."""

    def __init__(
        self,
        window,
        settings_window_class=SettingsWindow,
        project_root_getter=get_project_root,
        config_module=config,
        hotkeys_module=config_hotkeys,
    ):
        self.window = window
        self.settings_window_class = settings_window_class
        self.project_root_getter = project_root_getter
        self.config = config_module
        self.hotkeys = hotkeys_module

    def apply_user_settings(self):
        """Read settings.json and overlay matching config module attributes."""

        json_path = os.path.join(self.project_root_getter(), "settings.json")
        if hasattr(self.config, "ALERT_LAYOUT"):
            self.config.ALERT_LAYOUT = {} if os.path.exists(json_path) else defaults()
        if os.path.exists(json_path):
            try:
                with open(json_path, "r", encoding="utf-8") as settings_file:
                    user_settings = json.load(settings_file)
                    config.validate_vermillion_settings(user_settings)

                for key, value in user_settings.items():
                    if hasattr(self.config, key):
                        setattr(self.config, key, value)
            except Exception as exc:
                active_logger = getattr(self.window, "logger", None)
                if active_logger:
                    active_logger.error(f"加载用户配置失败: {exc}")

    def _exiting(self):
        controller = getattr(self.window, "alert_layout", None)
        return getattr(self.window, "_safe_exiting", False) or (
            controller is not None and controller.closed
        )

    def open_settings(self):
        """Create and display the settings dialog while hotkeys are paused."""

        window = self.window
        if self._exiting():
            return
        dialog = window.settings_window
        if dialog is not None:
            # A hidden dialog can still be unwinding a nested exec_().
            if isinstance(dialog, QDialog) and sip.isdeleted(dialog):
                return
            editor = getattr(dialog, "layout_editor", None)
            if (editor is not None and editor.closing) or not dialog.isVisible():
                return
            target = getattr(editor, "overlay", None)
            if target is None:
                target = dialog
            elif sip.isdeleted(target) or not target.isVisible():
                return
            target.raise_()
            target.activateWindow()
            return

        dialog = self.settings_window_class(window)
        window.settings_window = dialog
        try:
            dialog.settings_saved.connect(window.handle_settings_update)
            self.hotkeys.unhook_global_hotkeys(window)
            dialog.exec_()
        finally:
            window.settings_window = None
            # Normal completion emits finished. An interrupted exec_ may not.
            if isinstance(dialog, QDialog) and not sip.isdeleted(dialog):
                try:
                    editor = getattr(dialog, "layout_editor", None)
                    if editor is not None:
                        editor.shutdown()
                finally:
                    dialog.deleteLater()
            if not self._exiting():
                self.hotkeys.init_global_hotkeys(window)
                self.apply_user_settings()
                controller = getattr(window, "alert_layout", None)
                if controller is not None:
                    controller.reload()

    def handle_settings_update(self, new_settings):
        """Apply the existing subset of settings that can refresh immediately."""

        window = self.window
        if self._exiting():
            return
        for key, value in new_settings.items():
            setattr(self.config, key, value)
        if getattr(window, "alert_layout", None) is not None:
            window.alert_layout.reload()

        artifact = getattr(window, "artifact_notifier", None)
        if artifact is not None and "ARTIFACT_ALERT_ENABLED" in new_settings:
            if artifact.alert_enabled != self.config.ARTIFACT_ALERT_ENABLED:
                artifact.reset()

        if "ENEMY_COMPOSITION_ENABLED" in new_settings:
            recognition_controller = getattr(
                window,
                "recognition_controller",
                None,
            )
            if recognition_controller is not None:
                recognition_controller.set_enemy_composition_enabled(
                    bool(new_settings["ENEMY_COMPOSITION_ENABLED"])
                )

        control_font_size = get_control_font_size()
        if hasattr(window, "search_box"):
            from src.utils.font_uitils import set_font_size

            set_font_size(window.search_box, control_font_size)
        if hasattr(window, "combo_box"):
            from src.utils.font_uitils import set_font_size

            set_font_size(window.combo_box, control_font_size)
            set_font_size(window.combo_box.view(), control_font_size)
        if hasattr(window, "table_area"):
            apply_table_row_height(window.table_area)
        if hasattr(window, "main_menu_controller"):
            window.main_menu_controller.apply_menu_metrics()
            window.main_menu_controller.sync_artifact_menu_state()
        window.logger.info("配置已更新，部分功能已重载")
