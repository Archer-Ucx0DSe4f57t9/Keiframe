# src/map_handlers/map_variant_auto_resolver.py

from dataclasses import dataclass
from typing import Dict, Optional, Tuple, Set

from src import game_state_service
from src.game_readers.dialogue_portrait_detector import PortraitMonitor
from src.game_readers.minimap_red_dot_detector import (
    red_dot_detector,
    MinimapRedDotDetector,
)
from PyQt5.QtCore import Qt,QTimer
from src.presentation_modules.message_presenter import MessagePresenter
from src.presentation_modules.alert_layout_controller import bind_alert
from src.utils.logging_util import get_logger
from src.utils.window_utils import get_sc2_window_geometry
Region = Tuple[int, int, int, int]


@dataclass(frozen=True)
class MapVariantRule:
    rule_id: str

    start_second: int
    end_second: int
    region: Region
    region_mode: str
    target_map: Optional[str] = None

    # detector 确认参数
    min_confirmed_frames: int = 2
    min_score: float = 0.58
    high_score: float = 0.82
    extra_regions: Tuple[Region, ...] = ()


TEMPLE_RULE_ID = "temple_of_the_past_red_dot_branch"
TEMPLE_MAPS = ("往日神庙-A", "往日神庙-B")
VOID_MAPS = ("虚空撕裂-A", "虚空撕裂-B")
VOID_PORTRAIT_LEAD = 2


PORTRAIT_START = 188
PORTRAIT_END = 199
MIN_PRESENT_SECONDS = 3
STRONG_PORTRAIT = {"A": 2.5, "B": 2.0}
WEAK_PORTRAIT = 0.5
STRONG_DOT = 1.5
DECISION_MARGIN = 0.5


@dataclass(frozen=True)
class PortraitEvidence:
    branch: Optional[str]
    grade: str
    weight: float
    coverage: Tuple[int, ...]
    runs: Tuple[int, ...]
    events: Tuple[Tuple[int, str], ...]
    unavailable: Optional[str]


def classify_temple_portrait(samples, unavailable=None):
    """Last active state per second, retaining transitions within each second."""
    states = {}
    events = []
    absent_seen = renewed = off_seen = False
    fresh_late = set()
    for sample in samples:
        sec = sample.second
        states[sec] = sample.present
        if sample.event:
            events.append((sec, sample.event))
        if sample.event == "off":
            off_seen = True
        elif sample.event == "on":
            if sec in (190, 191) and off_seen:
                renewed = True
            if sec >= 195 and absent_seen:
                fresh_late.add(sec)
        if not sample.present:
            absent_seen = True

    def window(start, end):
        coverage = longest = run = 0
        for sec in range(start, end + 1):
            coverage += sec in states
            if not states.get(sec):
                run = 0  # absent and unobserved both break continuity
            elif (sec, "on") in events:
                run = 1
            else:
                run += 1
            longest = max(longest, run)
        return coverage, longest

    coverage, runs = zip(window(PORTRAIT_START, 189), window(190, 194), window(195, PORTRAIT_END))

    def vote(branch=None, grade="abstain"):
        weight = WEAK_PORTRAIT if branch else 0.0
        if grade == "strong":
            weight = STRONG_PORTRAIT[branch]
        return PortraitEvidence(branch, grade, weight, coverage, runs, tuple(events), unavailable)

    if unavailable or coverage[1] < MIN_PRESENT_SECONDS or not any(states.values()):
        return vote()
    residual = runs[0] and not (states.get(193) and states.get(194) or renewed)
    if runs[1] >= MIN_PRESENT_SECONDS:
        return vote() if residual else vote("B", "strong")
    late_run = max((window(sec, 199)[1] for sec in fresh_late), default=0)
    if late_run >= MIN_PRESENT_SECONDS:
        return vote("A", "strong")
    if late_run >= 2:
        return vote("A", "weak")
    if runs[1] >= 2 and not residual and not runs[2]:
        return vote("B", "weak")
    return vote()


def classify_temple_onset(low, high, race=None):
    """Classify the bracket between the last clear frame and the first red dot."""
    # At the very first B second, the preceding clear frame can be one tick earlier.
    if low == 193 and high == 194 and race in (None, "Protoss"):
        return "B"
    if race == "Protoss":
        bands = ((194, 196, "B"), (199, 201, "A"))
    elif race in ("Terran", "Zerg"):
        bands = ((197, 199, "B"), (202, 204, "A"))
    else:
        bands = ((194, 198, "B"), (200, 204, "A"))
    return next((branch for start, end, branch in bands if start <= low <= high <= end), None)


TEMPLE_RULE = MapVariantRule(
    rule_id=TEMPLE_RULE_ID,
    start_second=190,
    end_second=205,
    # 首波中心约 (47, 211)，外圈可以超出这个中心判定区域。
    region=(35, 199, 59, 223),
    region_mode=MinimapRedDotDetector.REGION_CENTER_IN,
)

# B 分支的首波红点可出现在小地图左侧或上方约 (150, 24) 处。
VOID_RULES = (
    MapVariantRule(
        rule_id="void_trashing_red_dot_branch",
        start_second=180,
        end_second=190,
        # 以绿箭头所在的竖线为界，忽略左侧基地交战，出点不限高度。
        region=(125, 0, 264, 259),
        region_mode=MinimapRedDotDetector.REGION_CORE_BBOX_IN,
        target_map=VOID_MAPS[0],
    ),
    MapVariantRule(
        rule_id="void_thrashing_right",
        start_second=240,
        end_second=250,
        region=(2, 94, 108, 189),
        extra_regions=((125, 3, 173, 57),),
        region_mode=MinimapRedDotDetector.REGION_CORE_BBOX_IN,
        target_map=VOID_MAPS[1],
    ),
)


def void_portrait_run(samples, start, end):
    """只统计窗口内新起框的连续游戏秒，排除前一段对话和缺测秒。"""
    last = None
    run = longest = 0
    for sample in samples:
        if not start <= sample.second <= end:
            continue
        if not sample.present:
            run = 0
        elif sample.event == "on":
            run = 1
        elif run and sample.second != last:
            run = run + 1 if sample.second == last + 1 else 0
        last = sample.second
        longest = max(longest, run)
    return longest


def void_first_wave_absent(result):
    """窗口逐秒覆盖。允许 6119 短秒，但不能用某一秒的密集截图代替整段观测。"""
    rule = VOID_RULES[0]
    frames = result.get("clear_frames", {})
    counts = [frames.get(sec, 0) for sec in range(rule.start_second, rule.end_second + 1)]
    return not result.get("suspect_frames") and all(counts) and counts.count(1) <= 2


class MapVariantAutoResolver:
    """
    根据小地图红点和对话头像框自动选择地图分支。

    只负责：
    1. 根据当前地图和游戏时间启动 monitor。
    2. 读取后台识别器的结果。
    3. 决定切换到哪个地图分支。
    4. 调用 message_presenter 提示最终选择结果。

    不负责：
    1. 红点图像识别。
    2. 表格刷新。
    3. 地图数据加载。
    """
    
    VARIANT_ALERT_OFFSET_X = 800
    VARIANT_ALERT_OFFSET_Y = 100
    VARIANT_ALERT_HEIGHT = 40
    VARIANT_ALERT_FONT_SIZE = 20
    VARIANT_ALERT_VERTICAL_OFFSET = -7
    VARIANT_ALERT_COLOR = "rgb(255,255,255)"
    VARIANT_ALERT_AUTO_HIDE_MS = 10_000

    def __init__(self, parent=None, logger=None):
        self.parent = parent
        self.window = parent
        self.logger = logger or get_logger(__name__)

        # 不在启动阶段创建 MessagePresenter，避免透明分层窗口影响主界面初始化。
        self.message_presenter = None

        self._current_overlay_kind = None
        self._variant_message_token = 0

        self.monitor_ids: Dict[str, str] = {}
        self._temple_pending = None
        self.portrait = PortraitMonitor(game_state_service.state, PORTRAIT_START, PORTRAIT_END)
        self._closed = False

        self.resolved_rule_ids: Set[str] = set()

        self.disabled_by_manual: bool = False
        self.manual_disable_reason: Optional[str] = None

    def reset(self) -> None:
        """
        新游戏、离开游戏、reset_game_info 时调用。
        """
        self.stop_all_monitors()
        self.monitor_ids.clear()
        self.resolved_rule_ids.clear()
        self.disabled_by_manual = False
        self.manual_disable_reason = None
        self._hide_variant_message()
        self.logger.debug("[MapVariantAutoResolver] reset completed")
        
    def disable_by_manual(self, reason: str = "manual_selection") -> None:
        """
        用户手动选择 A/B 后，本局不要再自动改分支。
        """
        self.disabled_by_manual = True
        self.manual_disable_reason = reason
        self.stop_all_monitors()
        self._hide_variant_message()
        self.logger.info(
            "[MapVariantAutoResolver] disabled by manual action: %s",
            reason,
        )

    def shutdown(self):
        if self._closed:
            return
        self._closed = True
        self.stop_all_monitors()
        self._hide_variant_message()
        self.portrait.shutdown()
        red_dot_detector.stop_worker()

    def map_changed(self, previous, current):
        if previous in TEMPLE_MAPS and current not in TEMPLE_MAPS:
            self.resolved_rule_ids.discard(TEMPLE_RULE_ID)
        elif previous in VOID_MAPS and current not in VOID_MAPS:
            self.resolved_rule_ids.difference_update(rule.rule_id for rule in VOID_RULES)
        else:
            return
        self.stop_all_monitors()
        self._hide_variant_message()

    def manual_map_activated(self, name):
        if name in TEMPLE_MAPS:
            self.disable_by_manual("temple_dropdown")
        elif name in VOID_MAPS:
            self.disable_by_manual("void_dropdown")

    def review_temple_race(self):
        if (self._temple_pending and self._get_current_map_name() in TEMPLE_MAPS
                and not self._closed and not self.disabled_by_manual and game_state_service.state.is_in_game):
            return self._resolve_temple_evidence(TEMPLE_RULE, self._temple_pending)
        return False

    def update(self, current_seconds: int, is_in_game: bool) -> bool:
        """
        每个游戏秒调用一次。

        Returns:
            True: 本次发生了自动切图，调用方应跳过本轮 map_event_manager.update_events()
            False: 没有切图，可以继续原逻辑
        """
        if self._closed:
            return False
        if not is_in_game:
            self.stop_all_monitors()
            self._hide_variant_message()
            return False

        if self.disabled_by_manual:
            return False

        current_map = self._get_current_map_name()
        if not current_map:
            return False

        if current_map in VOID_MAPS:
            return self._update_void(current_seconds)
        if current_map not in TEMPLE_MAPS:
            self.stop_all_monitors()
            self._hide_variant_message()
            return False

        if TEMPLE_RULE_ID in self.resolved_rule_ids:
            return False
        if PORTRAIT_START <= current_seconds <= PORTRAIT_END and self._temple_pending is None:
            self.portrait.start_window(PORTRAIT_START, PORTRAIT_END)
        if current_seconds < TEMPLE_RULE.start_second:
            return False
        return self._update_temple(TEMPLE_RULE, current_seconds)

    def stop_all_monitors(self) -> None:
        self.portrait.reset()
        self._temple_pending = None
        for rule_id, monitor_id in list(self.monitor_ids.items()):
            try:
                red_dot_detector.stop_monitor(monitor_id)
                self.logger.debug(
                    "[MapVariantAutoResolver] stopped monitor: rule=%s monitor=%s",
                    rule_id,
                    monitor_id,
                )
            except Exception:
                self.logger.exception(
                    "[MapVariantAutoResolver] failed to stop monitor: rule=%s monitor=%s",
                    rule_id,
                    monitor_id,
                )

        self.monitor_ids.clear()

    def _get_current_map_name(self) -> Optional[str]:
        # 优先用 UI 当前值，因为自动切图最终也是 combo_box 驱动
        try:
            if hasattr(self.window, "combo_box"):
                text = self.window.combo_box.currentText()
                if text:
                    return text
        except Exception:
            pass

        return game_state_service.state.current_selected_map

    def _start_monitor(self, rule: MapVariantRule) -> None:
        monitor_id = red_dot_detector.start_monitor(
            duration_s=float("inf"),  # 游戏暂停不消耗窗口
            game_window=(rule.start_second, rule.end_second),
            local_patch=(15, 180, 80, 244) if rule.rule_id == TEMPLE_RULE_ID else None,
            region=rule.region,
            extra_regions=rule.extra_regions,
            track_absence=rule is VOID_RULES[0],
            region_mode=rule.region_mode,
            min_confirmed_frames=rule.min_confirmed_frames,
            min_score=rule.min_score,
            high_score=rule.high_score,
        )

        self.monitor_ids[rule.rule_id] = monitor_id

        self.logger.debug(
            "[MapVariantAutoResolver] monitor started: "
            "rule=%s monitor=%s window=%s-%s region=%s mode=%s",
            rule.rule_id,
            monitor_id,
            rule.start_second,
            rule.end_second,
            rule.region,
            rule.region_mode,
        )

    def _update_temple(self, rule, current_seconds):
        evidence = self._temple_pending
        if evidence is None:
            if current_seconds > PORTRAIT_END:
                self.portrait.stop()
            if rule.rule_id not in self.monitor_ids and current_seconds <= rule.end_second:
                self._start_monitor(rule)
            monitor_id = self.monitor_ids.get(rule.rule_id)
            result = red_dot_detector.get_result(monitor_id) if monitor_id else {}
            detections = result.get("detections", [])
            if not detections and current_seconds <= rule.end_second:
                return False
            portrait = classify_temple_portrait(*self.portrait.snapshot())
            if current_seconds <= PORTRAIT_END and not portrait.unavailable and portrait.grade != "strong":
                return False
            self.logger.info(
                "神庙采样 frames=%s last_second=%s max_gap=%.3f detections=%d status=%s",
                result.get("frame_updates", 0), result.get("last_second"),
                result.get("max_gap", 0.0), len(detections), result.get("reason"),
            )
            evidence = (detections[0] if detections else {}, result.get("max_gap", 0.0), portrait)
        return self._resolve_temple_evidence(rule, evidence)

    def _resolve_temple_evidence(self, rule, evidence):
        dot, max_gap, portrait = evidence
        wait_race = False
        low = dot.get("previous_empty_second")
        high = dot.get("first_game_second")
        start = dot.get("coverage_start_second")
        race = game_state_service.state.enemy_race
        reason = "红点前缺少有效空帧" if dot else "窗口内未确认首波红点"
        target = None
        if low is not None and high is not None:
            target = classify_temple_onset(low, high)
            reason = "首波时序" if target else "时序不唯一"
            # A later capture gap cannot erase clear observations in the entire B band.
            covered = (start is not None and start <= 194
                       or set(range(194, 199)).issubset(dot.get("prior_empty_seconds", ())))
            if target == "A" and not covered:
                target = None
                reason = "早段采样不足"
            if covered and 194 <= low <= 199 <= high <= 204:
                if race not in ("Protoss", "Terran", "Zerg"):
                    wait_race = portrait.grade != "strong"
                    reason = "红点分界待复核"
                else:
                    target = classify_temple_onset(low, high, race)
                    reason = "种族复核" if target else "首波时间区间与种族不匹配"

        if wait_race and self._temple_pending is not None:
            return False
        self._stop_monitor_for_rule(rule.rule_id)
        self.portrait.reset()
        dot_weight = STRONG_DOT if target else 0.0
        scores = {"A": 0.0, "B": 0.0}
        if target:
            scores[target] += dot_weight
        if portrait.branch:
            scores[portrait.branch] += portrait.weight
        conflict = bool(target and portrait.grade == "strong" and target != portrait.branch)
        choice = None
        if not wait_race and abs(scores["A"] - scores["B"]) >= DECISION_MARGIN:
            choice = max(scores, key=scores.get)
        if conflict:
            decision = "头像与红点不一致，按头像"
        elif target and target == portrait.branch:
            decision = "头像与红点一致，"
        elif target:
            decision = reason
        elif choice:
            decision = "按头像"
        else:
            decision = reason

        self.logger.info(
            "神庙分支 onset=%s-%s confirmed=%s coverage_start=%s empty_seconds=%s max_gap=%.3f "
            "race=%s dot=%s dot_weight=%.1f dot_reason=%s portrait=%s score_A=%.1f score_B=%.1f "
            "conflict=%s target=%s reason=%s",
            low, high, dot.get("confirmed_game_second"), start, dot.get("prior_empty_seconds"),
            max_gap, race, target, dot_weight, reason, portrait, scores["A"], scores["B"],
            conflict, choice, decision,
        )
        if wait_race:
            self._temple_pending = evidence
            self._show_variant_message(
                f"神庙首波时间接近分界，暂用{self._get_current_map_name()}，待识别敌方种族后复核"
            )
            return False

        self._temple_pending = None
        self.resolved_rule_ids.add(rule.rule_id)
        if choice is None:
            self._show_variant_message(f"神庙{reason}，头像证据不足，暂用{self._get_current_map_name()}")
            return False
        switched = self._switch_map(f"往日神庙-{choice}")
        self._show_variant_message(f"神庙{decision}匹配庙 {choice}")
        return switched

    def _update_void(self, current_seconds):
        # 若主线程跨窗口跳秒，先结算上一窗口，再在同一轮开启下一窗口。
        for rule in VOID_RULES:
            if rule.rule_id in self.resolved_rule_ids:
                continue
            warmup = rule.start_second - VOID_PORTRAIT_LEAD
            if current_seconds < warmup:
                return False
            ended = current_seconds > rule.end_second
            if rule.rule_id not in self.monitor_ids:
                if ended:
                    self.resolved_rule_ids.add(rule.rule_id)
                    continue
                self.portrait.start_window(warmup, rule.end_second)
                self._start_monitor(rule)
            if current_seconds < rule.start_second:
                return False

            if ended:
                self.portrait.stop()
            result = red_dot_detector.get_result(self.monitor_ids[rule.rule_id])
            dots = result.get("detections", ())
            samples, unavailable = self.portrait.snapshot()
            run = 0 if unavailable else void_portrait_run(samples, rule.start_second, rule.end_second)
            # 双证据可提前确定。未看到首波必须等整个 3 分钟窗口结束再判断。
            if not ended and not (dots and (run or unavailable)):
                return False

            self._stop_monitor_for_rule(rule.rule_id)
            self.portrait.reset()
            self.resolved_rule_ids.add(rule.rule_id)
            self.logger.info(
                "虚空撕裂 window=%s-%s checking=%s dot=%s portrait_run=%s unavailable=%s "
                "frames=%s clear=%s suspect=%s",
                rule.start_second, rule.end_second, rule.target_map, dots[0] if dots else None,
                run, unavailable, result.get("frame_updates", 0),
                result.get("clear_frames"), result.get("suspect_frames"),
            )
            if dots:
                target = rule.target_map
                evidence = "首波红点和头像框" if run else "首波红点"
            elif rule is VOID_RULES[0]:
                # 新起的持续对话与空图冲突时留给 4 分钟复核，不能仅凭头像锁定 A 分支。
                if run >= MIN_PRESENT_SECONDS or not void_first_wave_absent(result):
                    continue
                target = VOID_MAPS[1]
                evidence = "3分钟连续未见首波红点，"
            else:
                if run < MIN_PRESENT_SECONDS:
                    self._show_variant_message(f"虚空撕裂首波证据不足，暂用{self._get_current_map_name()}")
                    continue
                target = rule.target_map
                evidence = "首波头像框"

            switched = self._switch_map(target)
            if self._get_current_map_name() != target:
                self.logger.warning("虚空撕裂切换未生效 target=%s evidence=%s", target, evidence)
                continue
            self.resolved_rule_ids.update(item.rule_id for item in VOID_RULES)
            self._show_variant_message(f"{evidence}匹配{target}")
            return switched
        return False

    def _stop_monitor_for_rule(self, rule_id: str) -> None:
        monitor_id = self.monitor_ids.pop(rule_id, None)
        if not monitor_id:
            return

        try:
            red_dot_detector.stop_monitor(monitor_id)
        except Exception:
            self.logger.exception(
                "[MapVariantAutoResolver] failed to stop monitor: rule=%s monitor=%s",
                rule_id,
                monitor_id,
            )

    def _switch_map(self, target_map: str) -> bool:
        current_map = self._get_current_map_name()

        if current_map == target_map:
            self.logger.debug(
                "[MapVariantAutoResolver] target map already selected: %s",
                target_map,
            )
            return False

        index = self.window.combo_box.findText(target_map)
        if index < 0:
            self.logger.warning(
                "[MapVariantAutoResolver] target map not found in combo_box: %s",
                target_map,
            )
            return False

        self.logger.info(
            "[MapVariantAutoResolver] switching map: %s -> %s",
            current_map,
            target_map,
        )

        # 防止 handle_map_selection 把这次自动切图误判成用户手动选择
        self.window.auto_map_variant_switching = True
        try:
            self.window.combo_box.setCurrentIndex(index)
        finally:
            self.window.auto_map_variant_switching = False

        return True

    #创建或返回 MessagePresenter 实例，确保它存在但不重复创建。
    def _ensure_message_presenter(self):
        if self.message_presenter is not None:
            return self.message_presenter

        # 先用 parent=None 更稳，避免它作为主窗口子控件参与主 UI 布局/绘制。
        self.message_presenter = MessagePresenter(None)
        self.message_presenter.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.message_presenter.hide()
        return self.message_presenter
      
    # 这个函数专门负责显示提示信息，和切图逻辑分开，方便以后调整提示时机和内容。
    def _show_variant_message(self, text, kind="map_variant"):
        sc2_rect = get_sc2_window_geometry()
        if not sc2_rect:
            self.logger.error("MapVariantAutoResolver 无法获取游戏窗口位置，跳过提示。")
            return

        presenter = self._ensure_message_presenter()

        sc2_x, sc2_y, sc2_width, _ = sc2_rect

        msg_x = sc2_x + int(self.VARIANT_ALERT_OFFSET_X)
        msg_y = sc2_y + int(self.VARIANT_ALERT_OFFSET_Y)
        msg_w = sc2_width
        msg_h = int(self.VARIANT_ALERT_HEIGHT)

        try:
            presenter.setAttribute(Qt.WA_TransparentForMouseEvents, True)

            refresh_show = self._current_overlay_kind != kind
            if refresh_show and presenter.isVisible():
                presenter.hide()

            managed = bind_alert(self.window, presenter, "map_variant")
            if not managed:
                presenter.move(msg_x, msg_y)
                presenter.resize(msg_w, msg_h)
                presenter.setFixedHeight(msg_h)

            presenter.update_message(
                text,
                self.VARIANT_ALERT_COLOR,
                x=msg_x,
                y=msg_y,
                width=msg_w,
                height=msg_h,
                font_size=int(self.VARIANT_ALERT_FONT_SIZE),
                sound_filename="",
                vertical_offset=int(self.VARIANT_ALERT_VERTICAL_OFFSET),
            )

            if not managed:
                presenter.show()
            presenter.raise_()
            self._current_overlay_kind = kind

            self._variant_message_token += 1
            token = self._variant_message_token
            QTimer.singleShot(
                int(self.VARIANT_ALERT_AUTO_HIDE_MS),
                lambda: self._hide_variant_message_if_token(token),
            )

            game_state_service.state.message_presenter_triggered = True

        except Exception as e:
            self.logger.error(f"MapVariantAutoResolver 显示分支提示失败: {e}")
            
    # 这个函数专门负责隐藏提示信息，和切图逻辑分开，方便以后调整提示时机和内容。
    def _hide_variant_message_if_token(self, token: int):
        if token != self._variant_message_token:
            return
        self._hide_variant_message()


    def _hide_variant_message(self):
        try:
            self._variant_message_token += 1
            if self.message_presenter is not None and self.message_presenter.isVisible():
                self.message_presenter.hide()
        except Exception:
            pass
        finally:
            self._current_overlay_kind = None
