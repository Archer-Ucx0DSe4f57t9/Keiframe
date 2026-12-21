# 处理游戏时间更新的逻辑
import time
import traceback

from src.map_handlers.map_loader import prepare_cradle_of_death


MALWARFARE_EVENT_DIAGNOSTIC_INTERVAL_SECONDS = 10.0


def _log_malwarfare_event_diagnostic(window, key, message, *args):
    now = time.monotonic()
    log_times = getattr(window, "_malwarfare_event_diag_times", None)
    if log_times is None:
        log_times = {}
        window._malwarfare_event_diag_times = log_times
    previous = log_times.get(key)
    if (
        previous is not None
        and now - previous < MALWARFARE_EVENT_DIAGNOSTIC_INTERVAL_SECONDS
    ):
        return
    log_times[key] = now
    window.logger.debug("[EventDiag] " + message, *args)


def update_game_time(window):
    """更新游戏时间显示和处理地图/突变事件 (原 TimerWindow.update_game_time)"""
    if getattr(window, "_cradle_tracking_closed", False) or getattr(window.game_state, "app_closing", False):
        return
    window.logger.debug('开始更新游戏时间')
    start_time = time.time()

    try:
        # 加载和退局时游戏时间可能为空。
        if hasattr(window, "commander_picker"):
            window.commander_picker.sync_from_state()

        cradle = prepare_cradle_of_death(window)
        if cradle is not None:
            cradle.consume_phases()
        # 从全局变量获取游戏时间
        if window.game_state.game_time:
            game_time = window.game_state.game_time
            window.logger.debug(f'从全局变量获取的原始时间数据: {game_time}')

            # 格式化时间显示
            hours = int(float(game_time) // 3600)
            minutes = int((float(game_time) % 3600) // 60)
            seconds = int(float(game_time) % 60)

            if hours > 0:
                formatted_time = f"{hours:02d}:{minutes:02d}:{seconds:02d}"
            else:
                formatted_time = f"{minutes:02d}:{seconds:02d}"

            window.current_time = formatted_time
            window.time_label.setText(formatted_time)

            window.logger.debug(f'游戏时间更新: {formatted_time} (格式化后), 原始数据: {game_time}')

            try:
                # 将当前时间转换为总秒数
                current_seconds = hours * 3600 + minutes * 60 + seconds

                # 判断“游戏秒”是否变化
                is_new_game_second = (window._last_dispatch_game_second != current_seconds)

                # === 突变信息相关 ===
                # 这类提醒按秒处理就够了
                if is_new_game_second and hasattr(window, 'mutator_manager'):
                    window.logger.debug(f'正在检查突变: {formatted_time} (格式化后), 原始数据: {game_time}')
                    window.mutator_manager.check_alerts(current_seconds, window.game_state.is_in_game)

                # === 地图信息相关 ===
                if hasattr(window, 'map_event_manager'):
                    window.logger.debug(f'正在检查地图事件: {formatted_time} (格式化后), 原始数据: {game_time}')
                    if window.is_map_Malwarfare:
                        # 净网行动 (Malwarfare) 逻辑
                        if not window.countdown_label.isVisible():
                            window.countdown_label.show()
                        if window.malwarfare_handler:
                            ocr_data = window.malwarfare_handler.get_latest_data()

                            if ocr_data:
                                _log_malwarfare_event_diagnostic(
                                    window,
                                    "state",
                                    "读取到 Handler 状态: data=%s, is_in_game=%r",
                                    ocr_data,
                                    window.game_state.is_in_game,
                                )
                                time_str = ocr_data.get('time')
                                is_paused = ocr_data.get('is_paused')

                                if is_paused:
                                    window.countdown_label.setText("(暂停)")
                                elif time_str:
                                    window.countdown_label.setText(f"({time_str})")
                                else:
                                    window.countdown_label.setText("")
                            else:
                                window.countdown_label.setText("")

                            # 这里先保持原逻辑，不做秒级节流
                            # 因为 OCR 数据刷新不一定和 game_time 完全同步
                            if ocr_data and not ocr_data.get('is_paused') and ocr_data.get('time'):
                                current_count = ocr_data.get('n', 1)
                                time_str = ocr_data.get('time')

                                try:
                                    parts = time_str.split(':')
                                    if len(parts) == 2:
                                        minutes = int(parts[0])
                                        seconds = int(parts[1])
                                        countdown_seconds = minutes * 60 + seconds

                                        _log_malwarfare_event_diagnostic(
                                            window,
                                            "event_manager",
                                            "进入 MapwarfareEventManager.update_events: "
                                            "count=%r, seconds=%r, is_in_game=%r",
                                            current_count,
                                            countdown_seconds,
                                            window.game_state.is_in_game,
                                        )

                                        window.map_event_manager.update_events(
                                            current_count,
                                            countdown_seconds,
                                            window.game_state.is_in_game
                                        )
                                    else:
                                        window.logger.error(f"从OCR接收到无效的时间格式: {time_str}")
                                except (ValueError, TypeError) as e:
                                    window.logger.error(f"解析OCR时间 '{time_str}' 失败: {e}")
                            else:
                                _log_malwarfare_event_diagnostic(
                                    window,
                                    "empty",
                                    "Handler 尚未生成可发布状态",
                                )
                                window.logger.debug("游戏暂停或无有效OCR数据，跳过地图事件更新。")
                    else:
                        # Phase confirmation or mutator recognition can arrive mid-second.
                        manager = window.map_event_manager
                        storm_changed = manager is not None and manager.sync_storm(
                            window.game_state.active_mutators, cradle.waves if cradle else None
                        )
                        if is_new_game_second or storm_changed:
                            map_variant_switched = False

                            if is_new_game_second and hasattr(window, "map_variant_auto_resolver"):
                                map_variant_switched = window.map_variant_auto_resolver.update(
                                    current_seconds=current_seconds,
                                    is_in_game=window.game_state.is_in_game,
                                )

                            if manager is not None and not map_variant_switched:
                                window.map_event_manager.update_events(
                                    current_seconds,
                                    window.game_state.is_in_game,
                                )

                # === 突变因子识别器相关 ===
                if is_new_game_second and hasattr(window, 'mutator_and_enemy_race_recognizer'):
                    window.logger.debug(f'尝试推送到因子识别器时间 {current_seconds}')
                    window.mutator_and_enemy_race_recognizer.update_game_time(current_seconds)

                # ===神器提醒相关 ===
                if is_new_game_second and hasattr(window, 'artifact_notifier'):
                    window.logger.debug(f'尝试推送到 ArtifactNotifier 时间 {current_seconds}')
                    window.artifact_notifier.update_game_time(current_seconds)
                
                # === 补给提醒相关 ===
                if is_new_game_second and hasattr(window, 'supply_notifier'):
                    window.logger.debug(f'尝试推送到 SupplyNotifier 时间 {current_seconds}')
                    window.supply_notifier.update_game_time(current_seconds)
                    
                # === 倒计时模块相关 ===
                if is_new_game_second and hasattr(window, 'countdown_manager'):
                    window.countdown_manager.update_game_time(
                        current_seconds,
                        window.game_state.is_in_game
                    )

                # 更新“已分发秒数”
                if is_new_game_second:
                    window._last_dispatch_game_second = current_seconds

            except Exception as e:
                window.logger.error(f'调整表格滚动位置和颜色失败: {str(e)}\n{traceback.format_exc()}')

        else:
            window.logger.debug('未获取到有效的游戏时间数据')
            window.time_label.setText("00:00")

        # DB alerts occupy the top rows. Refresh the wave after their IDs are known.
        if (cradle is not None and cradle is window.cradle_handler
                and window.game_state.game_time is not None):
            remaining = cradle.refresh_alerts(int(window.game_state.game_time), window.game_state.enemy_race)
            label = window.countdown_label
            if remaining is None:
                label.hide()
                label.setText("")
            else:
                minutes, seconds = divmod(remaining, 60)
                label.setText(f"({minutes}:{seconds:02d})")
                label.show()

    except Exception as e:
        window.logger.error(f'获取游戏时间失败: {str(e)}\n{traceback.format_exc()}')
        window.time_label.setText("00:00")

    window.logger.debug(f'本次更新总耗时：{time.time() - start_time:.2f}秒\n')
