from importlib import import_module
import os
import traceback
from PyQt5.QtWidgets import QTableWidgetItem, QPushButton
from PyQt5.QtGui import QBrush, QColor
from PyQt5.QtCore import Qt
from src.utils.fileutil import get_resources_dir
from src.map_handlers.map_event_manager import MapEventManager
from src.map_handlers.vermillion import handler as vermillion
from src.map_handlers.vermillion.timeline import format_standard_wave
from src.map_handlers.malwarfare.malwarfare_event_manager import (
    MapwarfareEventManager,
)
from src.map_handlers.malwarfare.malwarfare_map_handler import MalwarfareMapHandler
from src.map_handlers.malwarfare.malwarfare_map_handler_legacy import (
    MalwarfareMapHandler as LegacyMalwarfareMapHandler,
)
from src.db.map_daos import load_map_by_name
from src.ui.main_window_layout import (
    apply_malwarfare_table_columns,
    apply_standard_map_table_columns,
)
from src import config, game_state_service


def stop_cradle_of_death(window):
    handler = getattr(window, "cradle_handler", None)
    if handler is None:
        return
    state = window.game_state
    with state.screenshot_lock:
        if state.cradle_capture is handler:
            state.cradle_capture = None
    window.cradle_handler = None
    if not getattr(window, "is_map_Malwarfare", False) and hasattr(window, "countdown_label"):
        window.countdown_label.hide()
        window.countdown_label.setText("")
    handler.shutdown()


def update_cradle_of_death(window):
    if getattr(window, "_cradle_tracking_closed", False):
        return
    state = window.game_state
    language = config.current_game_language
    active = (
        getattr(state, "current_selected_map", None) == "死亡摇篮"
        and language in ("zh", "en")
        and state.is_in_game and not state.app_closing
        and state.game_time is not None and state.game_time > 60
    )
    handler = getattr(window, "cradle_handler", None)
    if handler is not None and (
        not active or language != handler.language or state.current_game_id != handler.game_id
        or state.cradle_capture is not handler
    ):
        stop_cradle_of_death(window)
        handler = None
    if not active:
        return
    if handler is None:
        module = import_module("src.map_handlers.Cradle of Death")
        handler = module.CradleOfDeathMapHandler(
            state.current_game_id, window.toast_manager, window.logger, language=language
        )
        handler.start()
        window.cradle_handler = handler
        with state.screenshot_lock:
            state.cradle_capture = handler
    return handler.update(int(state.game_time), state.enemy_race)


def create_malwarfare_handler(game_state):
    """Create one language-specific handler; inference never rechecks language."""

    language = str(config.current_game_language).lower()
    if language == "zh":
        return MalwarfareMapHandler(game_state=game_state)
    if language == "en":
        return LegacyMalwarfareMapHandler(game_state=game_state)
    raise ValueError(f"不支持的净网行动游戏语言: {config.current_game_language!r}")


def _handler_runtime_diagnostics(handler):
    getter = getattr(handler, "get_runtime_diagnostics", None)
    if callable(getter):
        return getter()
    worker = getattr(handler, "_running_thread", None)
    worker_alive = bool(worker is not None and worker.is_alive())
    return {
        "runtime_enabled": False,
        "handler_running_flag": bool(getattr(handler, "_running", False)),
        "worker_alive": worker_alive,
        "selected_model_width": None,
    }

def handle_version_selection(window):
    """处理地图版本按钮选择事件 (原 TimerWindow.on_version_selected)"""
    sender = window.sender()
    if not sender or not isinstance(sender, QPushButton):
        return

    # 玩家手动点击 左/右、A/B、神/人虫 按钮后，本局禁用自动分支。
    # 自动分支不会走这个函数，所以这里可以认为是明确的手动覆盖。
    if (
        not getattr(window, "auto_map_variant_switching", False)
        and hasattr(window, "map_variant_auto_resolver")
    ):
        window.map_variant_auto_resolver.disable_by_manual("version_button")

    # 取消其他按钮的选中状态
    for btn in window.version_buttons:
        if btn != sender:
            btn.setChecked(False)

    # 获取当前地图名称的前缀
    current_map = window.combo_box.currentText()
    if not current_map:
        return

    # 根据按钮文本和地图前缀构造新的地图名称
    prefix = current_map.rsplit('-', 1)[0]
    new_map = f"{prefix}-{sender.text()}"

    # 在下拉框中查找并选择新地图
    index = window.combo_box.findText(new_map)
    if index >= 0:
        window.combo_box.setCurrentIndex(index)

def handle_map_selection(window, map_name):
    
    # 设置列宽函数
    def get_event_and_army_column_width_factor(map_name) ->tuple:
        match map_name:
            case '往日神庙-A':
                return 0.5,0.5
            case '往日神庙-B':
                return 0.5,0.5
            case '升格之链':
                return 0.4,0.6
        return 0.6,0.4
    """处理地图选择变化事件 (原 TimerWindow.on_map_selected)"""
    # 检查是否是由用户手动选择触发的
    keep_vermillion = vermillion.prepare_selection(window, map_name)
    if hasattr(window, 'toast_manager') and window.toast_manager:
        if map_name == "死亡摇篮" and getattr(window, "cradle_handler", None) is not None:
            # Race recognition reloads the same DB table. Keep active wave warning/sound state.
            for alert_id in tuple(window.toast_manager.map_alerts):
                if not alert_id.startswith("cradle_of_death_phase_"):
                    window.toast_manager.remove_alert(alert_id)
        elif not keep_vermillion:
            window.toast_manager.clear_all_alerts()
        
        # 添加日志记录，帮助调试地图选择来源
        is_auto_map_variant_switching = getattr(window, "auto_map_variant_switching", False)
        
        # 只有在不是自动切换地图版本的情况下，才将 manual_map_selection 设置为 True
        if (
            not is_auto_map_variant_switching
            and not window.manual_map_selection
            and window.sender() == window.combo_box
        ):
            window.manual_map_selection = True
            window.logger.info('用户手动选择了地图')
        
    previous_map = game_state_service.state.current_selected_map
    if previous_map != map_name and hasattr(window, "map_variant_auto_resolver"):
        window.map_variant_auto_resolver.map_changed(previous_map, map_name)
    window.logger.debug(
        "[MapDiag] 地图选择进入: requested=%r, ui_current=%r, previous_state=%r, "
        "handler_exists=%s",
        map_name,
        window.combo_box.currentText(),
        previous_map,
        window.malwarfare_handler is not None,
    )
    game_state_service.state.current_selected_map = map_name
    if map_name != '死亡摇篮':
        stop_cradle_of_death(window)
    
    # 在地嗪图识别到神族时，自动切换到神族模式
    if map_name == '机会渺茫-人虫' and window.game_state.enemy_race == 'Protoss':
        new_map = '机会渺茫-神'
        window.logger.info(f"检测到 '机会渺茫-人虫' 且种族为 Protoss，尝试切换到: {new_map}")
        
        index = window.combo_box.findText(new_map)
        if index >= 0:
            # 如果目标地图已经是新地图，则跳过 set，避免无限循环
            if window.combo_box.currentText() != new_map:
                window.combo_box.setCurrentIndex(index)
                # 重要：在 setCurrentIndex 后，信号会再次触发 handle_map_selection
                return 
            else:
                window.logger.info("目标地图已是 '机会渺茫-神'，继续加载。")
        else:
            window.logger.warning(f"未在下拉框中找到地图: {new_map}，继续加载原地图。")   
         
        
    # 根据地图名称实例化正确的事件管理器
    if map_name == '净网行动':
        window.logger.info("检测到特殊地图 '净网行动'，正在启用 MalwarfareEventManager。")
        window.map_event_manager = MapwarfareEventManager(window.table_area, window.toast_manager, window.logger)
        window.is_map_Malwarfare = True
        
        desired_language = str(config.current_game_language).lower()
        if (
            window.malwarfare_handler is not None
            and getattr(window.malwarfare_handler, "lang", None) != desired_language
        ):
            window.logger.info(
                "净网行动语言已从 %r 切换为 %r，重建 Handler 并清除旧 OCR 状态。",
                getattr(window.malwarfare_handler, "lang", None),
                desired_language,
            )
            window.malwarfare_handler.shutdown()
            window.malwarfare_handler = None

        if window.malwarfare_handler is None:
            window.logger.info("创建并启动 MalwarfareMapHandler 实例。")
            try:
                window.malwarfare_handler = create_malwarfare_handler(
                    window.game_state
                )
            except Exception:
                window.logger.exception(
                    "Malwarfare Runtime 初始化失败；不会静默回退到其他 OCR 模型。"
                )
                raise
            window.malwarfare_handler.reset()
            window.malwarfare_handler.start()
            runtime_diagnostics = _handler_runtime_diagnostics(
                window.malwarfare_handler
            )
            window.logger.debug(
                "[HandlerDiag] MalwarfareMapHandler 已创建: enable_3840=%s, "
                "running_flag=%s, worker_alive=%s",
                runtime_diagnostics["runtime_enabled"],
                runtime_diagnostics["handler_running_flag"],
                runtime_diagnostics["worker_alive"],
            )
        else:
            runtime_diagnostics = _handler_runtime_diagnostics(
                window.malwarfare_handler
            )
            window.logger.debug(
                "[HandlerDiag] 复用现有 MalwarfareMapHandler: running_flag=%s, "
                "worker_alive=%s",
                runtime_diagnostics["handler_running_flag"],
                runtime_diagnostics["worker_alive"],
            )
        
        window.countdown_label.show()
        apply_malwarfare_table_columns(window.table_area)

    else:
        window.logger.info(f"使用标准地图 '{map_name}'，正在启用 MapEventManager。")
        if not keep_vermillion:
            window.map_event_manager = MapEventManager(window.table_area, window.toast_manager, window.logger)
        window.is_map_Malwarfare = False
        
        if window.malwarfare_handler is not None:
            window.logger.info("切换到其他地图，正在关闭 MalwarfareMapHandler。")
            window.malwarfare_handler.shutdown()
            window.malwarfare_handler = None
        
        event_width_factor, army_width_factor = get_event_and_army_column_width_factor(map_name)

        if map_name != "死亡摇篮" or getattr(window, "cradle_handler", None) is None:
            window.countdown_label.hide()
            window.countdown_label.setText("")
        apply_standard_map_table_columns(window.table_area, event_width_factor, army_width_factor)

    # 处理地图版本按钮组的显示 (原有的版本检测逻辑)
    if '-' in map_name:
        prefix = map_name.rsplit('-', 1)[0]
        suffix = map_name.rsplit('-', 1)[1]

        has_variant = False
        variant_type = None
        for i in range(window.combo_box.count()):
            other_map = window.combo_box.itemText(i)
            if other_map != map_name and other_map.startswith(prefix + '-'):
                has_variant = True
                other_suffix = other_map.rsplit('-', 1)[1]
                if other_suffix in ['左', '右'] and suffix in ['左', '右']:
                    variant_type = 'LR'
                elif other_suffix in ['A', 'B'] and suffix in ['A', 'B']:
                    variant_type = 'AB'
                elif other_suffix in ['神', '人虫'] and suffix in ['神', '人虫']:
                    variant_type = 'PZT'
                break

        if has_variant and variant_type:
            # 更新按钮文本
            if variant_type == 'LR':
                window.version_buttons[0].setText('左')
                window.version_buttons[1].setText('右')
            elif variant_type == 'AB':
                window.version_buttons[0].setText('A')
                window.version_buttons[1].setText('B')
            else:
                window.version_buttons[0].setText('神')
                window.version_buttons[1].setText('人虫')

            # 设置当前选中的按钮
            current_suffix = suffix
            for btn in window.version_buttons:
                btn.setChecked(btn.text() == current_suffix)

            window.map_version_group.show()
        else:
            window.map_version_group.hide()
    else:
        window.map_version_group.hide()
        
    # 加载地图文件内容并填充表格 (原有的文件加载和表格填充逻辑)
    try:
        
        map_data = load_map_by_name(window.maps_db, map_name)
        if map_data:
            window.logger.info(f'成功从数据库读取地图数据: {map_name}，记录数: {len(map_data)}')
            # 清空表格现有内容
            window.table_area.setRowCount(0)
            window.logger.debug('已清空表格现有内容')
            
            # 设置表格行数
            window.table_area.setRowCount(len(map_data))
            window.logger.debug(f'设置表格行数为: {len(map_data)}')
            
            # 填充表格内容
            for row, map_row in enumerate(map_data):
                if window.is_map_Malwarfare:
                    # 净网行动处理逻辑 (4列)
                    
                    count_text = str(map_row['count'])
                    time_text = str(map_row['time']['label'])
                    event_text = map_row['event']
                    army_text = map_row['army']
                    sound_text = map_row['sound']  # Sound 现在是第 5 列
                    hero_text = map_row['hero'] 

                    # 0. Count
                    count_item = QTableWidgetItem(count_text)
                    count_item.setTextAlignment(Qt.AlignLeft | Qt.AlignVCenter)
                    count_item.setForeground(QBrush(QColor(255, 255, 255)))
                    window.table_area.setItem(row, 0, count_item)
                    
                    # 1. Time
                    time_item = QTableWidgetItem(time_text)
                    time_item.setTextAlignment(Qt.AlignLeft | Qt.AlignVCenter)
                    time_item.setForeground(QBrush(QColor(255, 255, 255)))
                    window.table_area.setItem(row, 1, time_item)
                    
                    # 2. Event
                    event_item = QTableWidgetItem(event_text)
                    event_item.setTextAlignment(Qt.AlignLeft | Qt.AlignVCenter)
                    event_item.setForeground(QBrush(QColor(255, 255, 255)))
                    window.table_area.setItem(row, 2, event_item) 
                    
                    # 3. Army
                    army_item = QTableWidgetItem(army_text)
                    army_item.setTextAlignment(Qt.AlignLeft | Qt.AlignVCenter)
                    army_item.setForeground(QBrush(QColor(255, 255, 255)))
                    window.table_area.setItem(row, 3, army_item)
                    
                    # 4. Sound (隐藏列，音频文件)
                    sound_item = QTableWidgetItem(sound_text)
                    sound_item.setTextAlignment(Qt.AlignLeft | Qt.AlignVCenter)
                    sound_item.setForeground(QBrush(QColor(255, 255, 255)))
                    window.table_area.setItem(row, 4, sound_item)
                else:
                        # 标准地图处理逻辑 (2或3列)
                        
                        time_text = str(map_row['time']['label'])
                        event_text = map_row['event']
                        army_text = map_row['army']
                        sound_text = map_row['sound']  # Sound 现在是第 5 列
                        hero_text = map_row['hero'] 
                        
                        # 1. 时间单元格 (列 0)
                        time_item = QTableWidgetItem(time_text)
                        time_item.setTextAlignment(Qt.AlignLeft | Qt.AlignVCenter)
                        time_item.setForeground(QBrush(QColor(255, 255, 255)))
                        window.table_area.setItem(row, 0, time_item)
                        
                        # 2. 事件单元格 (列 1)
                        event_item = QTableWidgetItem(event_text)
                        event_item.setTextAlignment(Qt.AlignLeft | Qt.AlignVCenter)
                        event_item.setForeground(QBrush(QColor(255, 255, 255)))
                        window.table_area.setItem(row, 1, event_item)
                        if map_name == vermillion.MAP_NAME:
                            format_standard_wave(window.table_area, row, map_row["time"]["value"], event_text)
    
                        # 3. 兵种/备注单元格 (列 2)
                        army_item = QTableWidgetItem(army_text)
                        army_item.setTextAlignment(Qt.AlignLeft | Qt.AlignVCenter)
                        army_item.setForeground(QBrush(QColor(255, 255, 255)))
                        window.table_area.setItem(row, 2, army_item)
                        
                        # 4. 音频文件单元格 (列 3)
                        sound_item = QTableWidgetItem(sound_text)
                        sound_item.setTextAlignment(Qt.AlignLeft | Qt.AlignVCenter)
                        sound_item.setForeground(QBrush(QColor(255, 255, 255)))
                        window.table_area.setItem(row, 3, sound_item)
                        
                        # 5. 英雄事件单元格 (列 4)
                        hero_item = QTableWidgetItem(hero_text)
                        hero_item.setTextAlignment(Qt.AlignLeft | Qt.AlignVCenter)
                        hero_item.setForeground(QBrush(QColor(255, 255, 255)))
                        window.table_area.setItem(row, 4, hero_item)
        if map_name == vermillion.MAP_NAME:
            if not map_data:
                window.table_area.setRowCount(0)
            vermillion.bind_schedule(window, map_data or ())
    except Exception as e:
        window.logger.error(f'加载地图数据时出错: {str(e)}\n{traceback.format_exc()}')

        
