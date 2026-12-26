#mutator_manager
import asyncio
import os
import traceback
import time

import win32gui
from PyQt5.QtCore import Qt, QSize, QTimer
from PyQt5.QtGui import QIcon, QPixmap, QColor, QPainter
from PyQt5.QtWidgets import QWidget, QHBoxLayout, QPushButton, QGraphicsDropShadowEffect

from src import config
from src.utils.fileutil import get_resources_dir
from src.utils.logging_util import get_logger
from src.utils.temp_translate_utils import mutator_names_to_CHS
from src.presentation_modules.message_presenter import MessagePresenter
from src.presentation_modules.alert_layout_controller import bind_alert
from src.utils.window_utils import get_sc2_window_geometry
from src.game_state_service import state as game_state
from src.db.mutator_daos import load_mutator_by_name,get_all_mutator_names,get_all_notify_mutator_names
from src.game_readers.enemy_composition_unit_advisor import (
    get_enemy_composition_unit_advisor,
)


class MutatorManager(QWidget):
    MUTATOR_ACTIVATION_NOTICE_MAX_SECOND = 110
    MUTATOR_ACTIVATION_NOTICE_SECONDS = 5
    
    def __init__(self, parent=None, mutators_db=None, advisor=None):
        super().__init__(parent)
        self.logger = get_logger(__name__)

        try:
            self.enemy_composition_unit_advisor = (
                advisor
                if advisor is not None
                else get_enemy_composition_unit_advisor()
            )
        except Exception as exc:
            self.logger.error(
                f'初始化 Enemy Composition unit advisor 失败: {exc}'
            )
            self.enemy_composition_unit_advisor = None
        self._advisor_error_logged = False

        self.mutators_db = mutators_db
        self.mutator_names = get_all_mutator_names(self.mutators_db)
        self.notify_mutator_names = get_all_notify_mutator_names(self.mutators_db)
        # 突变因子提醒标签和定时器
        self.mutator_alert_labels = {}
        self.mutator_alert_timers = {}
        self.mutator_buttons = []

        self.active_mutator_time_points = {}

        # 增加一个字典来跟踪当前正在显示的提醒时间点，避免重复触发
        self.currently_alerting = {}
        self.warning_flash_states = {}
        self.warning_flash_timer = QTimer(self)
        self.warning_flash_timer.setInterval(self._warning_flash_interval_ms())
        self.warning_flash_timer.timeout.connect(self._on_warning_flash_timeout)
        
        # 因子识别成功后的短暂激活提示状态
        self._activation_notice_pending = set()
        self._activation_notice_until = {}
        self._activation_notice_announced = set()

        # 用于识别新一局以及离开游戏
        self._last_alert_check_second = None
        self._was_in_game = False

        self.init_mutator_ui()
        self.init_mutator_alerts()

    @staticmethod
    def _warning_flash_enabled():
        return bool(getattr(config, 'MUTATOR_WARNING_FLASH_ENABLED', True))

    @staticmethod
    def _warning_flash_interval_ms():
        return max(1, int(getattr(config, 'MUTATOR_WARNING_FLASH_INTERVAL_MS', 500)))

    def _start_warning_flash_timer(self):
        if not self._warning_flash_enabled():
            return

        interval_ms = self._warning_flash_interval_ms()
        if self.warning_flash_timer.interval() != interval_ms:
            self.warning_flash_timer.setInterval(interval_ms)
        if not self.warning_flash_timer.isActive():
            self.warning_flash_timer.start()

    def _stop_warning_flash_timer_if_idle(self):
        if not self.warning_flash_states or not self._warning_flash_enabled():
            self.warning_flash_timer.stop()

    @staticmethod
    def _alert_is_visible(alert):
        is_visible = getattr(alert, 'isVisible', None)
        if not callable(is_visible):
            return True
        try:
            return bool(is_visible())
        except Exception:
            return True

    @staticmethod
    def _state_color(state):
        if state.get('show_warning_color', False):
            return state['warning_color']
        return state['normal_color']

    def _refresh_warning_alert(self, mutator_name, state):
        alert = self.mutator_alert_labels.get(mutator_name)
        if alert is None or not self._alert_is_visible(alert):
            return

        alert.update_message(
            state['message'],
            self._state_color(state),
            x=state['x'],
            y=state['y'],
            width=state['width'],
            height=state['height'],
            font_size=state['font_size'],
            sound_filename=None,
            vertical_offset=state['vertical_offset'],
        )
        alert.setFixedHeight(state['height'])
        alert.adjustSize()

    def _on_warning_flash_timeout(self):
        """按现实时间切换每个突变事件的 warning 显示颜色。"""
        if not self._warning_flash_enabled():
            for mutator_name, state in self.warning_flash_states.items():
                state['show_warning_color'] = True
                self._refresh_warning_alert(mutator_name, state)
            self.warning_flash_timer.stop()
            return

        now = time.monotonic()
        interval_seconds = self._warning_flash_interval_ms() / 1000.0
        for mutator_name, state in list(self.warning_flash_states.items()):
            if not state.get('warning_active', False):
                self.warning_flash_states.pop(mutator_name, None)
                continue

            if now < state.get('next_toggle_time', now):
                continue

            state['show_warning_color'] = not state.get('show_warning_color', False)
            state['next_toggle_time'] = now + interval_seconds
            self._refresh_warning_alert(mutator_name, state)

        self._stop_warning_flash_timer_if_idle()

    def _clear_warning_flash_state(self, mutator_name):
        self.warning_flash_states.pop(mutator_name, None)
        self._stop_warning_flash_timer_if_idle()

    def _clear_warning_flash_states(self):
        self.warning_flash_states.clear()
        self.warning_flash_timer.stop()

    def _get_attention_units(self, content_to_show):
        """Return optional unit advice without affecting the base alert."""

        if self.enemy_composition_unit_advisor is None:
            return None

        try:
            attention_units = self.enemy_composition_unit_advisor.get_attention_units(
                game_state.enemy_composition,
                content_to_show,
            )
            self._advisor_error_logged = False
            return attention_units
        except Exception as exc:
            if not self._advisor_error_logged:
                self.logger.error(
                    f'Enemy Composition unit advisor 查询失败: {exc}'
                )
                self._advisor_error_logged = True
            return None

    def init_mutator_ui(self):
        """初始化突变因子按钮UI"""
        from PyQt5.QtWidgets import QVBoxLayout
        layout = QVBoxLayout(self)
        layout.setSpacing(1)
        layout.setContentsMargins(0, 5, 0, 0)

        mutator_list = self.mutator_names
        for mutator_name in mutator_list:
            btn = QPushButton()
            icon_path = os.path.join(get_resources_dir(), 'icons','mutators', f'{mutator_name}.png')

            original_pixmap = QPixmap(icon_path)
            if original_pixmap.isNull():
                self.logger.warning(f"警告: 无法加载图标: {icon_path}")
                continue

            transparent_pixmap = self.create_transparent_pixmap(original_pixmap, config.MUTATOR_ICON_TRANSPARENCY)
            gray_pixmap = self.create_gray_pixmap(original_pixmap)
            gray_transparent_pixmap = self.create_transparent_pixmap(gray_pixmap, config.MUTATOR_ICON_TRANSPARENCY)

            btn.setIcon(QIcon(gray_transparent_pixmap))
            btn.setIconSize(QSize(26, 26))
            btn.setFixedSize(32, 32)
            btn.setCheckable(True)
            btn.setToolTip(mutator_names_to_CHS.get(mutator_name.split('.')[0]))

            btn.setStyleSheet('''
                QPushButton { border: none; padding: 0px; 
                    border-radius: 3px; 
                    background-color: transparent; 
                    min-width: 30px; 
                    min-height: 30px; }
                QPushButton:checked { background-color: rgba(255, 255, 255, 0.1); margin-top: -1px; }
            ''')

            btn.original_icon = QIcon(transparent_pixmap)
            btn.gray_icon = QIcon(gray_transparent_pixmap)

            btn.setProperty("mutator_name", mutator_name)
            btn.toggled.connect(lambda checked, b=btn: self.on_mutator_toggled(b, checked))

            layout.addWidget(btn)
            self.mutator_buttons.append(btn)

        layout.addStretch()
        
        # 确保 MutatorManager 的尺寸适应所有按钮
        self.setFixedSize(layout.sizeHint())

    def create_transparent_pixmap(self, pixmap, opacity):
        """创建半透明的QPixmap"""
        transparent_pixmap = QPixmap(pixmap.size())
        transparent_pixmap.fill(Qt.transparent)
        painter = QPainter(transparent_pixmap)
        painter.setOpacity(opacity)
        painter.drawPixmap(0, 0, pixmap)
        painter.end()
        return transparent_pixmap

    def create_gray_pixmap(self, pixmap):
        """创建灰度的QPixmap"""
        gray_image = pixmap.toImage()
        for y in range(gray_image.height()):
            for x in range(gray_image.width()):
                color = gray_image.pixelColor(x, y)
                gray = int((color.red() * 0.299) + (color.green() * 0.587) + (color.blue() * 0.114))
                color.setRgb(gray, gray, gray, color.alpha())
                gray_image.setPixelColor(x, y, color)
        return QPixmap.fromImage(gray_image)

    def init_mutator_alerts(self):
        """初始化突变因子提醒标签"""

        for mutator_name in self.notify_mutator_names:
            icon_path = os.path.join(get_resources_dir(), 'icons','mutators', f'{mutator_name}.png')
            label = MessagePresenter(self.parent(), icon_path = icon_path)
            self.mutator_alert_labels[mutator_name] = label


    def on_mutator_toggled(self, button, checked):
        mutator_name = button.property("mutator_name")

        if game_state.active_mutators is None:
            game_state.active_mutators = []

        if checked:

            if mutator_name not in game_state.active_mutators:
                game_state.active_mutators.append(mutator_name)

            button.setIcon(button.original_icon)
            shadow = QGraphicsDropShadowEffect()
            shadow.setBlurRadius(10)
            shadow.setXOffset(3)
            shadow.setYOffset(3)
            shadow.setColor(QColor(0, 0, 0, 160))
            button.setGraphicsEffect(shadow)
            
            if(self.is_muatator_required_to_notify(mutator_name)==True):
                time_points = self.load_mutator_config(mutator_name)
                self.active_mutator_time_points[mutator_name] = time_points
                self.logger.debug(f"手动加载 {mutator_name} 配置。时间点数量: {len(time_points)}")
        else:
            button.setIcon(button.gray_icon)
            button.setGraphicsEffect(None)

            if mutator_name in game_state.active_mutators:
                game_state.active_mutators.remove(mutator_name)

            if mutator_name in self.active_mutator_time_points:
                del self.active_mutator_time_points[mutator_name]

            if mutator_name in self.currently_alerting:
                del self.currently_alerting[mutator_name]

            self._clear_activation_notice_runtime(mutator_name)
            self.hide_mutator_alert(mutator_name)


    def load_mutator_config(self, mutator_name):
        """加载突变因子配置文件"""
        try:
            time_points_info = []
            mutator_data = load_mutator_by_name(self.mutators_db,mutator_name)
            for a_mutator in mutator_data:
                time_points_info.append((a_mutator['time']['value'], a_mutator['content'],a_mutator['sound']))
            return time_points_info #dao已经排序

        except Exception as e:
            self.logger.error(f'加载突变因子配置失败: {str(e)}')
            self.logger.error(traceback.format_exc())
            return []

    def _reset_activation_notice_state(self, preserve_pending=False):
        """新一局开始或离开当前对局后，清空一次性激活提示状态。"""
        pending = (
            set(self._activation_notice_pending)
            if preserve_pending
            else set()
        )

        self._activation_notice_pending.clear()
        self._activation_notice_pending.update(pending)
        self._activation_notice_until.clear()
        self._activation_notice_announced.clear()


    def _queue_activation_notice(self, mutator_name):
        """
        将自动识别成功的提醒型因子加入待显示队列。

        手动点击按钮不会调用这里，因此不会因为手动开关按钮
        显示“自动识别成功”的提示。
        """
        if mutator_name not in self.notify_mutator_names:
            return

        if mutator_name in self._activation_notice_pending:
            return

        if mutator_name in self._activation_notice_until:
            return

        self._activation_notice_pending.add(mutator_name)
        self.logger.debug(f"已登记 {mutator_name} 的因子提醒激活提示。")


    def _clear_activation_notice_runtime(self, mutator_name):
        """因子被取消时，清掉尚未显示或正在显示的短提示。"""
        self._activation_notice_pending.discard(mutator_name)
        self._activation_notice_until.pop(mutator_name, None)


    def _build_activation_notice_message(self, mutator_name):
        if mutator_name == "AggressiveDeploymentProtoss":
            return "检测到敌方ai为神族，切换到部署神族。"

        display_name = mutator_names_to_CHS.get(mutator_name) or mutator_name
        display_name = str(display_name)

        if display_name.endswith("因子"):
            return f"{display_name}提醒已经激活"

        return f"{display_name}因子提醒已经激活"


    def _show_activation_notice_if_needed(
        self,
        mutator_name,
        current_seconds
    ):
        """
        显示或维持因子激活提示。

        返回 True：
            当前该因子的固定提醒行正在显示激活提示，
            本轮不能继续执行普通倒计时显示或隐藏逻辑。
        """
        max_second = int(getattr(
            config,
            "MUTATOR_ACTIVATION_NOTICE_MAX_SECOND",
            self.MUTATOR_ACTIVATION_NOTICE_MAX_SECOND,
        ))

        duration = max(1, int(getattr(
            config,
            "MUTATOR_ACTIVATION_NOTICE_SECONDS",
            self.MUTATOR_ACTIVATION_NOTICE_SECONDS,
        )))

        if mutator_name in self._activation_notice_pending:
            self._activation_notice_pending.discard(mutator_name)

            # sync_mutator_toggles 同一局可能调用多次
            if mutator_name in self._activation_notice_announced:
                return False

            self._activation_notice_announced.add(mutator_name)

            if current_seconds <= max_second:
                self._activation_notice_until[mutator_name] = (
                    current_seconds + duration
                )

                self.logger.debug(
                    f"显示 {mutator_name} 激活提示，"
                    f"current={current_seconds}, "
                    f"until={self._activation_notice_until[mutator_name]}。"
                )
            else:
                self.logger.info(
                    f"{mutator_name} 在 {current_seconds} 秒识别成功，"
                    f"超过激活提示上限 {max_second} 秒，不显示提示。"
                )

        until_second = self._activation_notice_until.get(mutator_name)

        if until_second is None:
            return False

        if current_seconds >= until_second:
            self._activation_notice_until.pop(mutator_name, None)
            return False

        self.show_mutator_alert(
            self._build_activation_notice_message(mutator_name),
            mutator_name=mutator_name,
            time_remaining=None,
            warning_sound_filename=None,
        )

        return True

    def check_alerts(self, current_seconds, is_in_game):
        """
        检查所有激活的突变因子，并持续更新倒计时提醒。
        此函数将由 qt_tui 中的 update_game_time 周期性调用。
        """
        try:
            current_seconds = int(float(current_seconds))
        except (TypeError, ValueError):
            return

        sc2_rect = get_sc2_window_geometry()

        if not sc2_rect or is_in_game == False:
            for label in self.mutator_alert_labels.values():
                label.hide()

            if is_in_game == False:
                self._clear_warning_flash_states()

            # 真正从游戏返回菜单时才清理
            if is_in_game == False and self._was_in_game:
                self._reset_activation_notice_state()
                self._last_alert_check_second = None

            self._was_in_game = False
            return

        # 游戏时间回退说明进入了新一局
        if (
            self._last_alert_check_second is not None
            and current_seconds < self._last_alert_check_second
        ):
            self._clear_warning_flash_states()
            # 识别同步可能先于本轮 check_alerts 调用，
            # 因此保留刚刚为新一局登记的 pending 提示。
            self._reset_activation_notice_state(
                preserve_pending=True
            )

        self._last_alert_check_second = current_seconds
        self._was_in_game = True

        for mutator_name, time_points_info in list(self.active_mutator_time_points.items()):
            
            #当前该因子的固定提醒行正在显示激活提示，本轮不能继续执行普通倒计时显示或隐藏逻辑。
            if self._show_activation_notice_if_needed(
                mutator_name,
                current_seconds
            ):
                continue

            next_deployment_info = None
            
            for deployment_seconds, content_text,sound_filename in time_points_info:
                if deployment_seconds > current_seconds:
                    next_deployment_info = (deployment_seconds, content_text,sound_filename)
                    break
            
            if not next_deployment_info:
                self.hide_mutator_alert(mutator_name)
                continue # 跳到下一个 mutator_name

            next_deployment_time = next_deployment_info[0]
            content_to_show = next_deployment_info[1]
            warning_sound_filename = next_deployment_info[2] if len(next_deployment_info[2]) > 0 else None

            if (next_deployment_time - current_seconds) <= config.MUTATOR_ALERT_SECONDS:
                time_remaining = next_deployment_time - current_seconds

                if (mutator_name == "AggressiveDeploymentProtoss" or mutator_name == "AggressiveDeployment"):
                    #部署因子涉及到强度信息
                     message = f"{int(time_remaining)}秒后：{mutator_names_to_CHS.get(mutator_name)} 强度：{content_to_show}"
                     attention_units = self._get_attention_units(content_to_show)
                     if attention_units:
                         message += f" 注意单位: {attention_units}"
                else:
                    #其他因子只涉及到数量，风暴不由mutatormanager播报
                    message = f"{int(time_remaining)}秒后：{mutator_names_to_CHS.get(mutator_name)}*{content_to_show} "


                self.show_mutator_alert(
                    message,
                    mutator_name,
                    time_remaining,
                    warning_sound_filename,
                    event_key=next_deployment_time,
                )
            else:
                self.hide_mutator_alert(mutator_name)


    def show_mutator_alert(
        self,
        message,
        mutator_name='deployment',
        time_remaining=None,
        warning_sound_filename=None,
        event_key=None,
    ):
        """
        显示/更新突变因子提醒，并根据剩余时间动态改变颜色。
        """
        if time_remaining is not None and time_remaining <= 0:
            self.hide_mutator_alert(mutator_name)
            return

        sc2_rect = get_sc2_window_geometry()

        if not sc2_rect:
            alert = self.mutator_alert_labels.get(mutator_name)
            if alert is not None:
                alert.hide()
            return

        sc2_x, sc2_y, sc2_width, sc2_height = sc2_rect
        alert_label = self.mutator_alert_labels.get(mutator_name)

        if not alert_label:
            self.logger.warning(f"警告：未找到 mutator_name: {mutator_name} 对应的提醒标签。")
            return

        line_height = int(getattr(config, 'MUTATOR_ALERT_LINE_HEIGHT', 32))
        font_size = int(getattr(config, 'MUTATOR_ALERT_FONT_SIZE', 19))

        if not isinstance(alert_label, MessagePresenter):
            icon_path = os.path.join(get_resources_dir(), 'icons','mutators', f'{mutator_name}.png')
            alert_label = MessagePresenter(self.parent(), icon_path=icon_path)
            self.mutator_alert_labels[mutator_name] = alert_label

        # 1. 设置标签的几何信息
        start_offset_y = int(getattr(config, 'MUTATOR_ALERT_OFFSET_Y', 324))
        alert_area_y = sc2_y + start_offset_y

        try:
            mutator_index = self.notify_mutator_names.index(mutator_name)
            alert_label_y = alert_area_y + (mutator_index * line_height)
        except ValueError:
            self.logger.warning(f"未知的 mutator 类型: {mutator_name}")
            return

        horizontal_indent = int(getattr(config, 'MUTATOR_ALERT_OFFSET_X', 19))
        alert_label_x = sc2_x + horizontal_indent

        # 设置窗口属性和大小
        alert_label.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        managed = bind_alert(self.window(), alert_label, "mutator", mutator_name, mutator_index)
        if not managed and (
                alert_label.x() != alert_label_x or alert_label.y() != alert_label_y
                or alert_label.width() != sc2_width or alert_label.height() != line_height):
            alert_label.move(alert_label_x, alert_label_y)

        # 动态更新文本和颜色。warning 相位、事件切换和音效状态由本 manager 保存。
        normal_color = config.MUTATOR_NORMAL_COLOR
        warning_color = config.MUTATOR_WARNING_COLOR
        warning_active = (
            time_remaining is not None
            and time_remaining > 0
            and time_remaining <= config.MUTATOR_WARNING_THRESHOLD_SECONDS
        )

        sound_filename = None
        if warning_active:
            state_event_key = event_key if event_key is not None else mutator_name
            state = self.warning_flash_states.get(mutator_name)
            if state is None or state.get('event_key') != state_event_key:
                flash_enabled = self._warning_flash_enabled()
                state = {
                    'event_key': state_event_key,
                    'warning_active': True,
                    'show_warning_color': not flash_enabled,
                    'next_toggle_time': time.monotonic() + (
                        self._warning_flash_interval_ms() / 1000.0
                    ),
                    'sound_played': False,
                }
                self.warning_flash_states[mutator_name] = state

            state.update({
                'warning_active': True,
                'message': message,
                'normal_color': normal_color,
                'warning_color': warning_color,
                'x': alert_label_x,
                'y': alert_label_y,
                'width': sc2_width,
                'height': line_height,
                'font_size': font_size,
                'vertical_offset': getattr(config, 'MUTATOR_VERTICAL_OFFSET', 0),
            })

            if not self._warning_flash_enabled():
                state['show_warning_color'] = True
                self.warning_flash_timer.stop()
            else:
                self._start_warning_flash_timer()

            text_color = self._state_color(state)
            if not state['sound_played'] and warning_sound_filename:
                sound_filename = warning_sound_filename
                state['sound_played'] = True
        else:
            self._clear_warning_flash_state(mutator_name)
            text_color = normal_color

        # 传递计算好的 font_size
        alert_label.update_message(
            message,
            text_color,
            x=alert_label_x, y=alert_label_y,
            width=sc2_width, height=line_height,
            font_size=font_size,
            sound_filename=sound_filename,
            vertical_offset=getattr(config, 'MUTATOR_VERTICAL_OFFSET', 0) # 从config读取垂直偏移，默认为0
        )
        if not managed:
            alert_label.setFixedHeight(line_height)
            alert_label.adjustSize()

    def hide_mutator_alert(self, mutator_name):
        """隐藏突变因子提醒"""
        self._clear_warning_flash_state(mutator_name)
        if mutator_name in self.mutator_alert_labels:
            self.mutator_alert_labels[mutator_name].hide()

    def reset(self):
        """清理本局 warning 状态和正在显示的突变提醒。"""
        self._clear_warning_flash_states()
        self.currently_alerting.clear()
        self._reset_activation_notice_state()
        self._last_alert_check_second = None
        self._was_in_game = False
        for label in self.mutator_alert_labels.values():
            label.hide()

    def shutdown(self):
        """停止 warning 闪烁定时器并清理提醒。"""
        self.reset()

    def get_current_screen(self):
        return self.parent().get_current_screen()

    def on_control_state_changed(self, unlocked):
        for btn in self.mutator_buttons:
            btn.setAttribute(Qt.WA_TransparentForMouseEvents, not unlocked)
            if btn.isChecked():
                # 激活状态 (彩色)
                btn.setIcon(btn.original_icon)
            else:
                # 非激活状态 (灰色)
                btn.setIcon(btn.gray_icon)

    def is_muatator_required_to_notify(self, mutator_name):
        """检查某个突变因子是否需要提醒"""
        return mutator_name in self.notify_mutator_names
    
    def sync_mutator_toggles(self, confirmed_mutators):
        """
        根据识别器确认的突变因子列表，同步按钮的选中状态。
        confirmed_mutators: 识别器确认的突变因子名称列表 (e.g., ['propagator', 'deployment'])
        """
        
        confirmed_mutators = list(confirmed_mutators or [])

        self.logger.debug(
            f"同步突变因子按钮状态: {confirmed_mutators}"
        )


        if 'AggressiveDeployment' in confirmed_mutators and game_state.enemy_race == 'Protoss':
            self.logger.info("检测到 AggressiveDeployment 且敌方种族为 Protoss，切换到 AggressiveDeploymentProtoss 变式。")
            self.logger.debug(
                f"AggressiveDeploymentProtoss 状态："
                f"in_mutators={'AggressiveDeploymentProtoss' in self.mutator_names}, "
                f"in_notify={'AggressiveDeploymentProtoss' in self.notify_mutator_names}"
            )
            confirmed_mutators.remove('AggressiveDeployment')
            confirmed_mutators.append('AggressiveDeploymentProtoss')

        # 将所有按钮的信号暂时阻塞，避免在同步过程中触发 on_mutator_toggled 逻辑
        for btn in self.mutator_buttons:
            btn.blockSignals(True)

        try:
            for btn in self.mutator_buttons:
                mutator_name = btn.property("mutator_name")
                should_be_checked = mutator_name in confirmed_mutators

                # 1. 确保按钮的选中状态正确
                btn.setChecked(should_be_checked)

                # 2. 手动同步 UI 和加载配置，因为信号被阻塞
                if should_be_checked:
                    #确定加载配置名称
                    config_name_to_load = mutator_name
                    if mutator_name == 'AggressiveDeployment' and game_state.enemy_race == 'Protoss':
                        config_name_to_load = 'AggressiveDeploymentProtoss'
                        self.logger.debug(f"应用变式: {mutator_name} + {game_state.enemy_race } -> 加载 {config_name_to_load}")

                    # 同步 UI 状态（图标和阴影）
                    btn.setIcon(btn.original_icon)
                    # 重新应用阴影效果（如果需要）
                    shadow = QGraphicsDropShadowEffect()
                    shadow.setBlurRadius(10)
                    shadow.setXOffset(3)
                    shadow.setYOffset(3)
                    shadow.setColor(QColor(0, 0, 0, 160))
                    btn.setGraphicsEffect(shadow)

                    # 重新加载配置 (核心步骤)
                    time_points = self.load_mutator_config(config_name_to_load)

                    if time_points:
                        self.logger.debug(f"配置 '{config_name_to_load}' 已成功加载 {len(time_points)} 个时间点。")
                    else:
                        # 如果没有时间点，可能是文件缺失或格式错误
                        self.logger.error(f"警告：配置 '{config_name_to_load}' 加载后时间点列表为空。")
                    
                    # 更新活动配置
                    self.active_mutator_time_points[mutator_name] = time_points #字典形式，键为原始mutator_name，在识别到protoss时可以更新值
                    # 自动识别成功且确实存在提醒配置时，登记激活提示
                    if (
                        time_points
                        and self.is_muatator_required_to_notify(mutator_name)
                    ):
                        self._queue_activation_notice(mutator_name)

                    self.logger.debug(f"通过同步加载 {mutator_name} 配置。")

                else:
                    # 同步 UI 状态 (灰色图标和清除阴影)
                    btn.setIcon(btn.gray_icon)
                    btn.setGraphicsEffect(None)

                    # 清除配置
                    if mutator_name in self.active_mutator_time_points:
                        del self.active_mutator_time_points[mutator_name]

                    self._clear_activation_notice_runtime(mutator_name)
                    self.hide_mutator_alert(mutator_name)
        except Exception as e:
                # 【捕获所有异常，并打印完整的堆栈信息】
                self.logger.error(f"FATAL ERROR during mutator sync: {str(e)}")
                self.logger.error(traceback.format_exc())
        finally:
            # 恢复所有按钮的信号
            for btn in self.mutator_buttons:
                btn.blockSignals(False)
