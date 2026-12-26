import os
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt5.QtWidgets import QApplication, QWidget

from src import config
from src.event_managers_and_notifiers.artifact_notifier import ArtifactNotifier
from src.event_managers_and_notifiers.supply_notifier import SupplyNotifier
from src.map_handlers.map_variant_auto_resolver import MapVariantAutoResolver
from src.event_managers_and_notifiers.enemy_composition_notifier import EnemyCompositionNotifier
from src.event_managers_and_notifiers.mutator_manager import MutatorManager
from src.presentation_modules import alert_layout as layout
from src.presentation_modules.alert_layout_controller import AlertLayoutController, bind_alert
from src.presentation_modules.message_presenter import MessagePresenter
from src.presentation_modules.toast_manager import ToastManager


class RuntimeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.client = (20, 40, 1920, 1080)
        self.geometry = lambda: self.client
        self.controller = AlertLayoutController(self.geometry)
        self.controller.layout = layout.defaults()
        self.owner = SimpleNamespace(alert_layout=self.controller, logger=Mock())
        self.addCleanup(self.controller.shutdown)

    def presenter(self, source):
        presenter = MessagePresenter()
        bind_alert(self.owner, presenter, source)
        self.addCleanup(presenter.hide)
        return presenter

    @patch("src.presentation_modules.message_presenter.shared_sound_manager.play")
    @patch.object(config, "ENEMY_COMPOSITION_ENABLED", True)
    def test_three_sources_update_and_delayed_hide(self, play):
        callbacks = []
        notifier = EnemyCompositionNotifier(
            self.owner, geometry_provider=self.geometry,
            single_shot=lambda _, callback: callbacks.append(callback))
        self.addCleanup(notifier.shutdown)
        artifact = self.presenter("artifact")
        variant = self.presenter("map_variant")
        artifact.update_message("5", "white", height=40)
        self.assertTrue(notifier.handle_panel_found())
        variant.update_message("A", "white", height=40)
        self.assertEqual(variant.y(), 240)
        self.assertTrue(notifier.show("Dominion Battlegroup"))
        artifact.update_message("Ready", "white", height=40, sound_filename="test.wav")
        callbacks[0]()
        self.assertEqual(variant.y(), 240)
        callbacks[1]()
        self.assertEqual(variant.y(), 200)
        artifact.hide()
        self.assertEqual(variant.y(), 160)
        self.controller.reset()
        self.assertFalse(variant.isVisible())
        play.assert_called_once_with("test.wav")

    @patch("src.presentation_modules.message_presenter.shared_sound_manager.play")
    def test_flash_after_client_move_and_save(self, play):
        manager = ToastManager(self.owner)
        self.addCleanup(manager.shutdown)
        with patch("src.presentation_modules.toast_manager.get_sc2_window_geometry", self.geometry):
            manager.show_map_countdown_alert("map_event_1", 1, "Wave", True, "wave.wav")
        presenter = manager.map_alerts["map_event_1"]
        self.client = (-2560, 30, 2560, 1440)
        self.controller.refresh()
        self.assertEqual(presenter.x(), -2541)
        new = layout.defaults()
        new["positions"]["map"] = layout.position("top_right", -70, 50)
        with patch.object(config, "ALERT_LAYOUT", new):
            self.controller.reload()
        manager._refresh_warning_alert("map_event_1", manager.warning_flash_states["map_event_1"])
        self.assertEqual(presenter.x()+presenter.width(), -70)
        self.assertEqual(presenter.y(), 80)
        play.assert_called_once_with("wave.wav")
        self.controller.shutdown()
        self.controller.shutdown()
        presenter.update_message("late", "red", height=40)
        self.assertFalse(presenter.isVisible())

    def test_mutator_finds_owner_through_main_container(self):
        owner = QWidget()
        owner.alert_layout = self.controller
        container = QWidget(owner)
        db = Mock()
        db.execute.return_value.fetchall.return_value = []
        with patch.object(MutatorManager, "init_mutator_ui"), patch.object(MutatorManager, "init_mutator_alerts"):
            manager = MutatorManager(container, db)
        manager.notify_mutator_names = ["First", "Second"]
        presenter = MessagePresenter(container)
        manager.mutator_alert_labels = {"Second": presenter}
        with patch("src.event_managers_and_notifiers.mutator_manager.get_sc2_window_geometry", self.geometry):
            manager.show_mutator_alert("text", "Second", time_remaining=12)
        self.assertIs(presenter.alert_placement[0], self.controller)
        self.client = (420, 300, 1920, 1080)
        self.controller.refresh()
        self.assertEqual(presenter.x(), 439)
        manager.shutdown()
        owner.close()

    @patch("src.presentation_modules.message_presenter.shared_sound_manager.play")
    @patch("src.event_managers_and_notifiers.artifact_notifier.get_sc2_window_geometry",
           return_value=(20, 40, 1920, 1080))
    @patch("src.event_managers_and_notifiers.supply_notifier.get_sc2_window_geometry",
           return_value=(20, 40, 1920, 1080))
    @patch("src.map_handlers.map_variant_auto_resolver.get_sc2_window_geometry",
           return_value=(20, 40, 1920, 1080))
    def test_producers_share_position_without_replaying_audio(self, variant_rect, supply_rect,
                                                            artifact_rect, play):
        owner = QWidget()
        owner.alert_layout = self.controller
        artifact = ArtifactNotifier(owner)
        supply = SupplyNotifier(owner, recognizer=Mock())
        variant = MapVariantAutoResolver(owner)
        try:
            artifact._show_message("5", "white", kind="timed_countdown")
            variant._show_variant_message("Route A")
            top = artifact.message_presenter.y()
            self.assertEqual(variant.message_presenter.y(), top + artifact.message_presenter.height())
            artifact._show_message("Ready", "white", "ready.wav", "ready")
            self.assertEqual(artifact.message_presenter.y(), top)
            supply._show_message({}, "white")
            popup = supply.message_presenter
            self.assertEqual(popup.x()+popup.width(), 20+1920-30)
            artifact.reset()
            self.assertEqual(variant.message_presenter.y(), top)
            self.client = None
            self.controller.refresh()
            self.assertFalse(popup.isVisible())
            play.assert_called_once_with("ready.wav")
        finally:
            variant.shutdown()
            artifact.shutdown()
            supply.shutdown()
            owner.close()
