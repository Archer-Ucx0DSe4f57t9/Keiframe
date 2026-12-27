#tabs.py
# 这个文件定义了设置界面中各个选项卡的构建逻辑，使用了工厂模式来创建不同的设置页面
from PyQt5 import QtCore 
from PyQt5.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QTabWidget, 
                             QLabel, QLineEdit, QSpinBox, QDoubleSpinBox, 
                             QCheckBox, QPushButton, QColorDialog, QMessageBox, 
                             QFormLayout, QScrollArea, QDialog, QComboBox, QGroupBox,
                             QTableWidget, QTableWidgetItem, QHeaderView)
from src import config
from src.settings_window.dpi_scaling import scale_px
from src.settings_window.excel_dialogs import CONFIG_LABELS
from src.settings_window.widgets import ColorInput, ThemedSpinBox, ThemedDoubleSpinBox
    # --- TABS ---
class SettingsTabsBuilder:
    @staticmethod
    def _layout_link(parent, layout, source):
        button = QPushButton("在「提醒布局」中调整位置")
        button.setAutoDefault(False)
        button.clicked.connect(lambda: parent.layout_editor.open_group(source))
        layout.addRow("显示位置:", button)

    @staticmethod
    def _create_hint_label(text, style_sheet=None):
        label = QLabel(text)
        label.setProperty("uiRole", "hint")
        label.setWordWrap(True)
        if style_sheet:
            label.setStyleSheet(style_sheet)
        return label
    @staticmethod
    def create_general_tab(parent):
        tab = QWidget()
        layout = QFormLayout()

        # 游戏语言设置 - 目前主要影响净网行动和补给识别时使用的语言，将来也会影响到敌方AI构成识别等功能
        parent.add_row(
            layout,
            "当前游戏语言 (Game Language):",
            'current_game_language',
            'combo',
            items=[
                ("简体中文", "zh"),
                ("English", "en"),
            ]
        )

        parent.add_row(
            layout,
            "启动时界面状态 (Startup State):",
            'START_LOCKED',
            'combo',
            items=[("解锁", False), ("锁定", True)]
        )
        parent.widgets['START_LOCKED']['widget'].setToolTip("保存后下次启动生效")

        gb_window = QGroupBox("窗口与表格设置 (Window & Table)")
        gl_window = QFormLayout(gb_window)
        parent.add_row(gl_window, "主窗口位置:", 'MAIN_WINDOW_POS', 'point')
        parent.add_row(gl_window, "主窗口宽度:", 'MAIN_WINDOW_WIDTH', 'spin', max=2000)
        parent.add_row(gl_window, "背景颜色:", 'MAIN_WINDOW_BG_COLOR', 'color')
        parent.add_row(gl_window, "表格字体大小:", 'TABLE_FONT_SIZE', 'spin', min=8, max=72)
        parent.add_row(gl_window, "表格高度:", 'TABLE_HEIGHT', 'spin', max=1000)
        layout.addRow(gb_window)

        gb = QGroupBox("日志与调试设置 (Logging & Debugging)")
        gl = QFormLayout(gb)
        parent.add_row(gl, "日志等级:", 'LOG_LEVEL', 'combo', items=['DEBUG', 'INFO', 'WARNING', 'ERROR'])
        parent.add_row(gl, "调试模式:", 'debug_mode', 'bool')
        parent.add_row(gl, "调试倍率:", 'debug_time_factor', 'double', min=0.1, max=20.0)
        layout.addRow(gb)

        sb = QGroupBox("提示声音设置(Alert Sound Settings)")
        sl = QFormLayout(sb)
        parent.add_row(sl, "音量 (0-100):", 'ALERT_SOUND_VOLUME', 'spin', max=100)
        parent.add_row(sl, "同名警告冷却 (秒):", 'ALERT_SOUND_COOLDOWN', 'spin', max=60)
        layout.addRow(sb)

        tab.setLayout(layout)
        parent.tabs.addTab(tab, "常规设置")
  
    @staticmethod
    def create_interface_tab(parent):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)

        content = QWidget()
        layout = QFormLayout(content)
        layout.setContentsMargins(8, 8, 12, 12)
        layout.setVerticalSpacing(14)
        layout.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)


        # 2. Memo 设置
        gb_memo = QGroupBox("笔记 (Memo) 设置")
        gl_memo = QFormLayout(gb_memo)
        gl_memo.setVerticalSpacing(10)
        gl_memo.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)

        hint_memo = SettingsTabsBuilder._create_hint_label(
            "将笔记图片放在根目录下的 resources/memo/ 中。地图名不含路线后缀，例如机会渺茫-人虫和机会渺茫-神都用“机会渺茫”。\n"
            "优先读取 {地图名}_{指挥官中文名}.png，例如机会渺茫_阿巴瑟.png。未确定指挥官或找不到专属图片时，自动读取 {地图名}.png，例如机会渺茫.png。\n"
            "解锁后点击 📝 或使用临时显示快捷键，笔记会在数秒后消失。使用切换快捷键可持续显示，再按一次关闭。鼠标操作可穿透笔记。"
        )
        gl_memo.addRow(hint_memo)
        
        parent.add_row(gl_memo, "笔记透明度 (0-1):", 'MEMO_OPACITY', 'double', step=0.1)
        SettingsTabsBuilder._add_compact_row(parent, gl_memo, "时长设置:", [
            ("持续时间 (ms):", 'MEMO_DURATION', 'spin', {'max': 60000}),
            ("淡出时间 (ms):", 'MEMO_FADE_TIME', 'spin', {'max': 5000}),
        ])
        layout.addRow(gb_memo)

        # 3. 自定义倒计时
        gb_cd = QGroupBox("自定义倒计时 (Custom Countdown)")
        gl_cd = QFormLayout(gb_cd)
        gl_cd.setVerticalSpacing(10)
        gl_cd.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)

        parent.add_row(gl_cd, "最大同时存在数量:", 'COUNTDOWN_MAX_CONCURRENT', 'spin', min=1, max=10)
        SettingsTabsBuilder._add_compact_row(parent, gl_cd, "显示设置:", [
            ("警告时间 (秒):", 'COUNTDOWN_WARNING_THRESHOLD_SECONDS', 'spin', {'max': 9999}),
            ("显示颜色:", 'COUNTDOWN_DISPLAY_COLOR', 'color', {}),
        ])
        parent.add_row(gl_cd, "倒计时选项列表:", 'COUNTDOWN_OPTIONS', 'countdown_list')
        layout.addRow(gb_cd)

        scroll.setWidget(content)
        parent.tabs.addTab(scroll, "通用提示")

    @staticmethod
    def create_auto_alert_tab(parent):
        """自动读取画面触发的提示配置。"""
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)

        content = QWidget()
        layout = QFormLayout(content)
        layout.setContentsMargins(8, 8, 12, 12)
        layout.setVerticalSpacing(14)
        layout.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)

        # =========================
        # 1. 神器提醒设置
        # =========================
        gb_artifact = QGroupBox("神器提醒设置 (Artifact Alert)")
        gl_artifact = QFormLayout(gb_artifact)
        gl_artifact.setVerticalSpacing(10)
        gl_artifact.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        parent.add_row(gl_artifact, "启用神器提醒:", 'ARTIFACT_ALERT_ENABLED', 'switch')

        hint_mode = SettingsTabsBuilder._create_hint_label(
            "指示器变得不是严格灰色时：时间上更灵敏，但可能误判。\n"
            "指示器出现明显神器图标时：判断神器已经就绪更准确，但会有明显延迟。\n"
            "该设置会同时影响普通模式、周期模式和神器检测重置。目前建议周期模式使用后者更好匹配时间。\n目前状态判断只会在泽拉图存活时进行。"
            
        )
        gl_artifact.addRow(hint_mode)

        parent.add_row(
            gl_artifact,
            "神器就绪状态判定:",
            'ARTIFACT_READY_DETECTION_MODE',
            'combo',
            items=[
                ("指示器变得不是严格灰色时", "not_idle"),
                ("指示器出现明显神器图标时", "ready"),
            ]
        )

        hint1 = SettingsTabsBuilder._create_hint_label(
            "神器提醒周期只在110-180秒时生效。提醒周期不生效时会单纯按照顶部神器指示变成绿色时提示神器，会有固定几秒钟延迟。\n"
            "生效时会在顶部神器指示器变灰后固定时间后自动提醒，而不是等到顶部识别到有神器时提醒。也不会提醒第一个神器。\n"
            "此时既不会提醒第一个神器，在捡完最后一个神器后下个周期到时时，神器提醒会依旧保持到无神器发现（即指示器一直没变绿色）超时前。"
        )
        gl_artifact.addRow(hint1)

        SettingsTabsBuilder._add_compact_row(parent, gl_artifact, "定时参数:", [
            ("神器提醒周期（秒）:", 'ARTIFACT_TIMED_TRIGGER_SECONDS', 'spin', {'max': 300}),
            ("无神器发现超时（秒）:", 'ARTIFACT_TIMED_TRIGGER_NO_NOT_IDLE_TIMEOUT_SECONDS', 'spin', {'max': 300}),
            ("提前倒计时（秒）:", 'ARTIFACT_TIMED_COUNTDOWN_ADVANCE_SECONDS', 'spin', {'max': 120}),
        ])

        SettingsTabsBuilder._layout_link(parent, gl_artifact, "artifact")

        SettingsTabsBuilder._add_compact_row(parent, gl_artifact, "字体布局:", [
            ("高度:", 'ARTIFACT_ALERT_HEIGHT', 'spin', {'max': 300}),
            ("字号:", 'ARTIFACT_ALERT_FONT_SIZE', 'spin', {'max': 100}),
            ("文字垂直偏移:", 'ARTIFACT_ALERT_VERTICAL_OFFSET', 'spin', {'min': -100, 'max': 100}),
        ])

        parent.add_row(gl_artifact, "提示颜色:", 'ARTIFACT_ALERT_COLOR', 'color')
        parent.add_row(gl_artifact, "提示音频:", 'ARTIFACT_ALERT_SOUND', 'line')

        layout.addRow(gb_artifact)


        # =========================
        # 2. 敌方特殊单位识别与提醒
        # =========================
        gb_enemy_composition = QGroupBox(
            "敌方特殊单位识别与提醒 (Enemy Composition)"
        )
        gl_enemy_composition = QFormLayout(gb_enemy_composition)
        gl_enemy_composition.setVerticalSpacing(10)
        gl_enemy_composition.setFieldGrowthPolicy(
            QFormLayout.AllNonFixedFieldsGrow
        )

        hint_enemy_composition = SettingsTabsBuilder._create_hint_label(
            "启用后识别到敌方 AI 构成时，会根据识别结果在相关事件中提示需要注意的特殊单位。"
        )
        gl_enemy_composition.addRow(hint_enemy_composition)

        parent.add_row(
            gl_enemy_composition,
            "启用敌方特殊单位识别和提醒:",
            'ENEMY_COMPOSITION_ENABLED',
            'switch',
        )
        layout.addRow(gb_enemy_composition)


        # =========================
        # 3. 人口提醒设置
        # =========================
        gb_supply = QGroupBox("人口提醒设置 (Supply Alert)")
        gl_supply = QFormLayout(gb_supply)
        gl_supply.setVerticalSpacing(10)
        gl_supply.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)

        hint_supply = SettingsTabsBuilder._create_hint_label(
            "人口提醒会自动读取右上角人口数值，并在接近当前人口上限时显示提示。4分钟前和4分钟后可使用不同的剩余人口阈值，以适配游戏节奏。\n"
            "人口上限超过最高提醒上限，或者人口上限在排除人口上限列表时不会触发提醒。"
        )
        gl_supply.addRow(hint_supply)

        parent.add_row(gl_supply, "启用人口提醒:", 'SUPPLY_ALERT_ENABLED', 'switch')

        SettingsTabsBuilder._add_compact_row(parent, gl_supply, "触发规则:", [
            ("阶段切换时间(秒):", 'SUPPLY_WARNING_PHASE_SWITCH_SECONDS', 'spin', {'max': 1200}),
            ("切换前剩余人口:", 'SUPPLY_WARNING_REMAINING_BEFORE_SWITCH', 'spin', {'max': 20}),
            ("切换后剩余人口:", 'SUPPLY_WARNING_REMAINING_AFTER_SWITCH', 'spin', {'max': 20}),
        ])

        SettingsTabsBuilder._add_compact_row(parent, gl_supply, "上限规则:", [
            ("最大提醒上限:", 'SUPPLY_MAX_ALERT_LIMIT', 'spin', {'max': 300}),
            ("排除人口上限:", 'SUPPLY_EXCLUDED_MAX_VALUES', 'line', {'width': 140}),
        ])

        parent.add_row(gl_supply, "提示文字:", 'SUPPLY_ALERT_TEXT', 'line')
        SettingsTabsBuilder._add_compact_row(parent, gl_supply, "闪烁字体颜色:", [
            ("颜色1:", 'SUPPLY_ALERT_COLOR_ONE', 'color', {}),
            ("颜色2:", 'SUPPLY_ALERT_COLOR_TWO', 'color', {}),
        ])

        SettingsTabsBuilder._add_compact_row(parent, gl_supply, "声音设置:", [
            ("提示音频:", 'SUPPLY_ALERT_SOUND', 'line', {'width': 180}),
            ("最短间隔(秒):", 'SUPPLY_SOUND_MIN_INTERVAL_SECONDS', 'spin', {'max': 300}),
        ])

        SettingsTabsBuilder._layout_link(parent, gl_supply, "supply")

        SettingsTabsBuilder._add_compact_row(parent, gl_supply, "字体布局:", [
            ("宽度:", 'SUPPLY_ALERT_WIDTH', 'spin', {'max': 1000}),
            ("高度:", 'SUPPLY_ALERT_HEIGHT', 'spin', {'max': 300}),
            ("字号:", 'SUPPLY_ALERT_FONT_SIZE', 'spin', {'max': 100}),
            ("文字垂直偏移:", 'SUPPLY_ALERT_VERTICAL_OFFSET', 'spin', {'min': -100, 'max': 100}),
        ])

        layout.addRow(gb_supply)


        scroll.setWidget(content)
        parent.tabs.addTab(scroll, "自动提示")
    
    @staticmethod
    def create_data_management_tab(parent):
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(10)

        # 1. 顶部导入导出按钮组（固定区）
        io_gb = QGroupBox("数据备份与恢复 (Excel)")
        io_layout = QVBoxLayout(io_gb)

        hint_label = SettingsTabsBuilder._create_hint_label(
            "注意：导入会覆盖 Excel 中列出的地图或突变因子的全部旧记录，未列出的项目保持不变。\n"
            "建议：若仅微调数据，请优先使用下方的“在线编辑”功能。\n"
            "建议提前备份resources/db内的map.db或者mutators.db文件，以防误操作导致数据丢失。"
        )
        hint_label.setStyleSheet("color: #d32f2f; font-weight: bold;")
        io_layout.addWidget(hint_label)

        btn_container = QHBoxLayout()
        for t, label in CONFIG_LABELS.items():
            btn_exp = QPushButton(f"导出{label}")
            btn_imp = QPushButton(f"导入{label}")
            btn_exp.clicked.connect(lambda _, x=t: parent.on_export_data(x))
            btn_imp.clicked.connect(lambda _, x=t: parent.on_import_excel(x))
            btn_container.addWidget(btn_exp)
            btn_container.addWidget(btn_imp)

        btn_container.addStretch()
        io_layout.addLayout(btn_container)
        layout.addWidget(io_gb, 0)

        # 2. 背板数据查看/编辑区（可伸缩主区域）
        view_gb = QGroupBox("背板数据在线编辑")
        view_layout = QVBoxLayout(view_gb)
        view_layout.setContentsMargins(10, 12, 10, 10)
        view_layout.setSpacing(8)

        # 顶部选择区
        sel_layout = QHBoxLayout()
        type_combo = QComboBox()
        name_combo = QComboBox()
        sel_layout.addWidget(QLabel("类型:"))
        sel_layout.addWidget(type_combo)
        sel_layout.addWidget(QLabel("目标:"))
        sel_layout.addWidget(name_combo)
        sel_layout.addStretch()
        view_layout.addLayout(sel_layout)

        # 中间表格区
        from src.settings_window.complex_inputs import UniversalConfigTable
        data_table = UniversalConfigTable()
        data_table.setMinimumHeight(420)
        data_table.setSizePolicy(data_table.sizePolicy().horizontalPolicy(), data_table.sizePolicy().Expanding)
        view_layout.addWidget(data_table, 1)

        # 底部按钮区
        edit_btn_layout = QHBoxLayout()
        add_btn = QPushButton("添加行")
        del_btn = QPushButton("删除行")
        save_db_btn = QPushButton("保存当前页到数据库 (Save to DB)")
        save_db_btn.setStyleSheet("background-color: #2196F3; color: white; font-weight: bold; min-height: 32px;")

        edit_btn_layout.addWidget(add_btn)
        edit_btn_layout.addWidget(del_btn)
        edit_btn_layout.addStretch()
        edit_btn_layout.addWidget(save_db_btn)
        view_layout.addLayout(edit_btn_layout)

        # 明确指定表格是主伸缩区
        view_layout.setStretch(0, 0)  # 顶部选择区
        view_layout.setStretch(1, 1)  # 表格区
        view_layout.setStretch(2, 0)  # 底部按钮区

        layout.addWidget(view_gb, 1)
        layout.setStretch(0, 0)
        layout.setStretch(1, 1)

        # 初始化下拉框
        type_combo.clear()
        for key, reg in parent.data_handler.BACKPLANE_REGISTRY.items():
            type_combo.addItem(reg['name'], key)

        def on_type_changed():
            name_combo.clear()
            config_key = type_combo.currentData()
            if not config_key:
                return

            res = parent.data_handler.get_names_by_type(config_key)
            for item in res:
                if isinstance(item, (list, tuple)) and len(item) == 2:
                    raw, chs = item
                    name_combo.addItem(chs, raw)
                else:
                    val = item[0] if isinstance(item, (list, tuple)) and len(item) > 0 else str(item)
                    name_combo.addItem(str(val), str(val))

            on_name_changed()

        def on_name_changed():
            config_key = type_combo.currentData()
            raw_name = name_combo.currentData()

            if config_key and raw_name:
                data = parent.data_handler.get_data_by_name(config_key, raw_name)
                data_table.update_table(config_key, data, raw_name, parent.data_handler.BACKPLANE_REGISTRY)

        def do_save_to_db():
            config_key = type_combo.currentData()
            raw_name = name_combo.currentData()

            if not config_key or not raw_name:
                return

            try:
                table_data = data_table.get_table_data()
                success, msg = parent.data_handler.save_backplane_to_db(config_key, raw_name, table_data)
                if success:
                    QMessageBox.information(parent, "成功同步到数据库", msg)
                else:
                    QMessageBox.critical(parent, "同步失败", msg)

            except ValueError as e:
                QMessageBox.warning(parent, "格式错误", str(e))
            except Exception as e:
                QMessageBox.critical(parent, "系统错误", f"同步异常: {str(e)}")

        type_combo.currentIndexChanged.connect(on_type_changed)
        name_combo.currentIndexChanged.connect(on_name_changed)
        add_btn.clicked.connect(data_table.add_new_row)
        del_btn.clicked.connect(data_table.remove_selected_row)
        save_db_btn.clicked.connect(do_save_to_db)

        on_type_changed()
        parent.tabs.addTab(tab, "背板信息")
    
    @staticmethod
    def create_map_settings_tab(parent):
        """地图与倒计时标签页"""
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        content = QWidget()
        layout = QFormLayout(content)

        # 1. 地图事件逻辑
        gb_alert = QGroupBox("地图事件倒计时设置(Map Event Countdown)")
        gl_alert = QFormLayout(gb_alert)
        SettingsTabsBuilder._add_compact_row(parent, gl_alert, "时间设定 (秒):", [
                ("提示时间:", 'MAP_ALERT_SECONDS', 'spin', {}),
                ("警告时间:", 'MAP_ALERT_WARNING_THRESHOLD_SECONDS', 'spin', {})
            ])
        parent.add_row(gl_alert, "正常文本颜色:", 'MAP_ALERT_NORMAL_COLOR', 'color')
        parent.add_row(gl_alert, "警告文本颜色:", 'MAP_ALERT_WARNING_COLOR', 'color')
        SettingsTabsBuilder._add_compact_row(parent, gl_alert, "闪烁设置:", [
            ("启用闪烁:", 'MAP_ALERT_WARNING_FLASH_ENABLED', 'switch', {}),
            (
                "闪烁间隔(ms):",
                'MAP_ALERT_WARNING_FLASH_INTERVAL_MS',
                'spin',
                {'min': 100, 'max': 5000},
            ),
        ])
        layout.addRow(gb_alert)

        # 2. 提示框通用布局 (Toast Layout)
        gb_layout = QGroupBox("地图事件提示位置设置 (Map Event Toast Layout)")
        gl_layout = QFormLayout(gb_layout)
        SettingsTabsBuilder._layout_link(parent, gl_layout, "map")
        SettingsTabsBuilder._add_compact_row(parent, gl_layout, "字体布局:", [
            ("行高:", 'TOAST_LINE_HEIGHT', 'spin', {'max': 200}),
            ("字号:", 'TOAST_FONT_SIZE', 'spin', {'max': 100}),
            ("文字垂直偏移:", 'TOAST_VERTICAL_OFFSET', 'spin', {'min': -100, 'max': 100})
        ])
        layout.addRow(gb_layout)

        duration_label = QLabel("显示时长:")
        SettingsTabsBuilder._add_compact_row(parent, layout, "熔火危机波次区间:", [
            ("持续提示:", 'VERMILLION_WAIT_PERSISTENT', 'switch', {}),
            (duration_label, 'VERMILLION_WAIT_SECONDS', 'spin', {}),
        ])
        persistent = parent.widgets['VERMILLION_WAIT_PERSISTENT']['widget']
        duration = parent.widgets['VERMILLION_WAIT_SECONDS']['widget']
        duration.setSuffix(" 秒")
        duration.setMinimumWidth(scale_px(88, getattr(parent, "_dpi_scale", 1.0)))

        def update_duration_mode(enabled):
            duration_label.setText("发现后显示:" if enabled else "等待时显示:")
            duration.setMinimum(0 if enabled else 1)
            hint = ("持续提示到本波确认，随后显示「已发现第 N 波」。设为 0 秒则立即收起。"
                    if enabled else "进入波次区间后仅提示指定的游戏秒数。确认本波或超时后立即收起。")
            duration.setToolTip(hint)
            persistent.setToolTip(hint)

        persistent.toggled.connect(update_duration_mode)
        update_duration_mode(persistent.isChecked())

        # 3. 搜索关键词
        parent.add_row(layout, "地图搜索别名映射:", 'MAP_SEARCH_KEYWORDS', 'dict')

        scroll.setWidget(content)
        parent.tabs.addTab(scroll, "地图提醒")
        

    @staticmethod
    def create_mutation_settings_tab(parent):
        """因子提示配置标签页"""
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        content = QWidget()
        layout = QFormLayout(content)

        # 1. 倒计时
        gb_alert = QGroupBox("突变因子倒计时设置 (Mutation Countdown)")
        gl_alert = QFormLayout(gb_alert)
        SettingsTabsBuilder._add_compact_row(parent, gl_alert, "时间设定 (秒):", [
            ("提示时间:", 'MUTATOR_ALERT_SECONDS', 'spin', {}),
            ("警告时间:", 'MUTATOR_WARNING_THRESHOLD_SECONDS', 'spin', {})
        ])
        parent.add_row(gl_alert, "正常文本颜色:", 'MUTATOR_NORMAL_COLOR', 'color')
        parent.add_row(gl_alert, "警告文本颜色:", 'MUTATOR_WARNING_COLOR', 'color')
        SettingsTabsBuilder._add_compact_row(parent, gl_alert, "闪烁设置:", [
            ("启用闪烁:", 'MUTATOR_WARNING_FLASH_ENABLED', 'switch', {}),
            (
                "闪烁间隔(ms):",
                'MUTATOR_WARNING_FLASH_INTERVAL_MS',
                'spin',
                {'min': 100, 'max': 5000},
            ),
        ])
        layout.addRow(gb_alert)

        # 3. 提示布局
        gb_layout = QGroupBox("因子图标消息设置 (Icon & Text Layout)")
        gl_layout = QFormLayout(gb_layout)
        SettingsTabsBuilder._layout_link(parent, gl_layout, "mutator")
        SettingsTabsBuilder._add_compact_row(parent, gl_layout, "字体布局:", [
            ("行高:", 'MUTATOR_ALERT_LINE_HEIGHT', 'spin', {'max': 200}),
            ("字号:", 'MUTATOR_ALERT_FONT_SIZE', 'spin', {'max': 100}),
            ("文字垂直偏移:", 'MUTATOR_VERTICAL_OFFSET', 'spin', {'min': -100, 'max': 100})
        ])
        parent.add_row(gl_layout, "图标透明度:", 'MUTATOR_ICON_TRANSPARENCY', 'double')
        layout.addRow(gb_layout)

        scroll.setWidget(content)
        parent.tabs.addTab(scroll, "因子提醒")

    @staticmethod
    def create_hotkey_tab(parent):
        tab = QWidget()
        layout = QFormLayout()
        
        parent.add_row(layout, "地图切换快捷键:", 'MAP_SHORTCUT', 'hotkey')
        parent.add_row(layout, "锁定窗口快捷键:", 'LOCK_SHORTCUT', 'hotkey')
        parent.add_row(layout, "笔记临时显示:", 'MEMO_TEMP_SHORTCUT', 'hotkey')
        parent.add_row(layout, "笔记开关显示:", 'MEMO_TOGGLE_SHORTCUT', 'hotkey')
        parent.add_row(layout, "自定义倒计时菜单:", 'COUNTDOWN_SHORTCUT', 'hotkey')
        parent.add_row(layout, "神器检测重置:", 'ARTIFACT_FORCE_RECOVERY_SHORTCUT', 'hotkey')
        parent.add_row(layout, "熔火危机补记进攻波:", 'VERMILLION_WAVE_SHORTCUT', 'hotkey')
        tab.setLayout(layout)
        parent.tabs.addTab(tab, "快捷键")

    @staticmethod
    def create_general_rec_tab(parent):
        """图像识别设置标签页"""
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        content = QWidget()
        layout = QFormLayout(content)
        
        hint_label = SettingsTabsBuilder._create_hint_label("[ 高级设置 ] 修改此处可能导致识别失效，请谨慎操作！\n", "color: #d32f2f; font-weight: bold;")
        layout.addRow(hint_label)
        
        # 种族因子识别区
        gb_icon = QGroupBox("种族/因子识别区域")
        gl_icon = QFormLayout(gb_icon)
        parent.add_row(gl_icon, "因子识别区域:", 'MUTATOR_AND_ENEMY_RACE_RECOGNIZER_ROI', 'roi')
        parent.add_row(gl_icon, "AI 种族识别区域:", 'ENEMY_COMP_RECOGNIZER_ROI', 'roi')
        layout.addRow(gb_icon)
        
        # 净网行动多语言 ROI - 注意这里现在正确调用了类方法
        gb_mw = QGroupBox("净网行动多语言识别区域 (ROI)")
        mw_layout = QVBoxLayout(gb_mw)
        roi_tabs = SettingsTabsBuilder.create_roi_tabs(parent) # 调用类方法创建 ROI 编辑器的标签页
        mw_layout.addWidget(roi_tabs)
        layout.addRow(gb_mw)

        # 偏移量
        parent.add_row(layout, "单英雄时坐标偏移:", 'MALWARFARE_HERO_OFFSET', 'spin')
        parent.add_row(layout, "原生双雄时坐标偏移:", 'MALWARFARE_ZWEIHAKA_OFFSET', 'spin')
        parent.add_row(layout, "录像播放时坐标偏移:", 'MALWARFARE_REPLAY_OFFSET', 'spin')
        
        scroll.setWidget(content)
        parent.tabs.addTab(scroll, "识别设置")

    @staticmethod
    def create_roi_tabs(parent):
        """[类方法] 创建中英双语 ROI 编辑器"""
        roi_tab_widget = QTabWidget()
        parent.roi_widgets = {} 

        # 从副本读取数据，确保“取消”逻辑生效
        current_roi = parent.current_config.get('MALWARFARE_ROI', getattr(config, 'MALWARFARE_ROI', {}))

        for lang in ['zh', 'en']:
            page = QWidget()
            layout = QFormLayout(page)
            parent.roi_widgets[lang] = {}
            regions = {'purified_count': '净化节点', 'time': '时间', 'paused': '暂停标识'}
            
            for key, label in regions.items():
                val = current_roi.get(lang, {}).get(key, ((0,0),(0,0)))
                (x1, y1), (x2, y2) = val
                roi_data = parent.create_roi_widget(x1, y1, x2, y2)
                parent.roi_widgets[lang][key] = roi_data['spins']
                layout.addRow(label, roi_data['box'])
                
            roi_tab_widget.addTab(page, "中文 (ZH)" if lang == 'zh' else "英文 (EN)")
        return roi_tab_widget

    ''''辅助函数合集'''
    @staticmethod
    def _create_widget_only(parent, key, widget_type, label_text, **kwargs):
        """内部工具：仅创建并注册控件，不添加到布局，供组合行使用"""
        val = parent.current_config.get(key)
        widget = None

        if widget_type == 'line':
            if hasattr(parent, "_format_tuple_line_value"):
                widget = QLineEdit(parent._format_tuple_line_value(key, val))
            else:
                widget = QLineEdit(str(val) if val is not None else "")
            widget.setMinimumWidth(kwargs.get('width', 160))
        
        elif widget_type == 'spin':
            widget = ThemedSpinBox()
            widget.setRange(kwargs.get('min', 0), kwargs.get('max', 9999))
            widget.setValue(int(val) if val is not None else 0)
            widget.setMinimumWidth(88)

        elif widget_type == 'double':
            widget = ThemedDoubleSpinBox()
            widget.setRange(kwargs.get('min', 0.0), kwargs.get('max', 1.0))
            widget.setSingleStep(kwargs.get('step', 0.01))
            widget.setValue(float(val) if val is not None else 0.0)
            widget.setMinimumWidth(96)

        elif widget_type == 'color':
            widget = ColorInput(str(val) if val is not None else "")
            widget.setMinimumWidth(120)

        elif widget_type == 'switch':
            widget_data = parent.create_switch_widget(bool(val))
            parent.widgets[key] = {
                'widget': widget_data['button'],
                'type': 'switch',
                'label': label_text,
            }
            return widget_data['box']

        if widget:
            if isinstance(widget, (QSpinBox, QDoubleSpinBox)):
                widget.setFocusPolicy(QtCore.Qt.StrongFocus)
                widget.installEventFilter(parent)

            parent.widgets[key] = {'widget': widget, 'type': widget_type, 'label': label_text}

        return widget

    @staticmethod
    def _add_compact_row(parent, layout, row_label, items):
        """将多个控件放入一行 QFormLayout"""
        container = QWidget()
        h_layout = QHBoxLayout(container)
        h_layout.setContentsMargins(0, 0, 0, 0)
        h_layout.setSpacing(12)

        for label, key, w_type, kwargs in items:
            caption = label if isinstance(label, QLabel) else QLabel(label)
            h_layout.addWidget(caption)
            widget = SettingsTabsBuilder._create_widget_only(parent, key, w_type, caption.text(), **kwargs)
            if widget:
                h_layout.addWidget(widget)

        h_layout.addStretch()
        layout.addRow(row_label, container)
