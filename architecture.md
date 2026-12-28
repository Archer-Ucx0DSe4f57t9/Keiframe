# KeiFrame 架构

本文描述当前源码的运行时架构、数据流、线程模型和扩展边界。产品目标与术语见 [`context.md`](context.md)，代理工作规范见 [`AGENTS.md`](AGENTS.md)。

## 1. 总览

KeiFrame 采用“共享游戏事实 + 主线程调度 + 专用识别器/状态机 + 覆盖层展示”的桌面应用结构。

```mermaid
flowchart LR
    SC2API[SC2 6119 API] --> GSS[game_state_service]
    SC2WIN[SC2 窗口画面] --> GSS
    GSS --> STATE[GlobalState]

    STATE --> READERS[game_readers]
    DB[(SQLite)] --> MAP[map_handlers]
    READERS --> MAP
    READERS --> NOTIFY[event managers / notifiers]
    STATE --> MAP
    STATE --> NOTIFY

    MAP --> UI[TimerWindow / Qt 主线程]
    NOTIFY --> UI
    UI --> PRESENT[presentation_modules]
    PRESENT --> OVERLAY[文字 / 图标 / 声音覆盖层]

    CONFIG[src/config.py + settings.json] --> UI
    ASSETS[resources/] --> READERS
    ASSETS --> PRESENT
```

核心原则是：

- `game_state_service` 产生事实，不决定如何展示。
- `game_readers` 识别画面，不推进 Qt 界面。
- `map_handlers` 和提醒管理器决定何时触发。
- `presentation_modules` 只负责把结果显示或播放出来。
- `AppRuntime` 负责运行时装配，`TimerWindow` 保留 Qt 边界；两者都不应成为业务算法的容器。

## 2. 启动顺序

入口为 `python -m src.main`：

1. `src/main.py` 解析项目根目录。
2. 在导入主要 PyQt UI 模块之前配置 Windows DPI awareness 与 Qt 固定物理像素环境变量。
3. 设置 Qt 的高 DPI、原生对话框和原生控件相关属性。
4. 先确定唯一的可写日志路径并完成超限轮换，再打开日志处理器；默认位置不可写时使用 LOCALAPPDATA，文件日志完全不可用时仍继续加载主 UI 字体并创建 `QApplication`。
5. 创建 `TimerWindow`；窗口先保存普通组合对象 `AppRuntime`，再由它启动装配；启用敌方组成识别时只尝试一次加载 OpenCV DNN PP-OCRv5 资源。
6. `AppRuntime` 打开地图和突变数据库连接，加载 `settings.json` 覆盖配置。
7. `AppRuntime` 按原顺序装配 UI、Toast、地图分支解析器、识别器、倒计时、神器和补给提醒，组件仍保存为 `TimerWindow` 属性并沿用原 Qt parent。
8. 注册全局快捷键、创建托盘与控制窗。
9. 启动后台游戏状态线程，并由 Qt 定时器每 200 ms 调用 `game_time_handler.update_game_time()`。
10. 加载地图列表中的第一张地图并显示置顶主窗口。

DPI 初始化顺序不可随意改变。主 UI 模块过早导入 PyQt，可能导致 Windows 缩放和坐标基准不一致。
游戏检查线程仍按既有顺序早于 `progress_signal` 和种族/突变信号连接启动；本轮只迁移创建位置，没有调整这一时序。

## 3. 线程与调度模型

| 执行上下文 | 创建位置 | 主要职责 | 与 UI 的交互 |
| --- | --- | --- | --- |
| Qt 主线程 | `src/main.py` | 窗口、表格、定时分发、状态机更新和展示 | 直接操作 Qt 控件 |
| 游戏检查线程 | `AppRuntime` 创建，入口仍为 `TimerWindow._run_async_game_scheduler()` | 运行 asyncio 循环、轮询 6119、调度截图 | 通过 `progress_signal` 通知主线程 |
| 截图 asyncio task | `game_state_service.check_for_new_game_scheduler()` | 约每 0.1 秒捕获活动 SC2 窗口并更新共享截图 | 只写 `GlobalState`，使用锁 |
| 突变/种族识别线程 | `Mutator_and_enemy_race_recognizer` | 从共享截图识别敌方种族和突变图标 | 通过 Qt signal 返回结果 |
| 敌方组成被动更新 | 复用 `Mutator_and_enemy_race_recognizer` 的 perception loop | 使用锁内复制、锁外处理的最新截图执行 tooltip 检测、OCR 和匹配 | 真实 `PANEL_FOUND`、确认和 expiry 分别通过 Qt signal 交给主线程；只有确认写入 `GlobalState.enemy_composition` |
| 净网行动识别线程 | `MalwarfareMapHandler` | 单序列调用 frozen OCR；Count 约 1 秒一次，Time/Paused 约 0.13 秒一次 | 主线程轮询其最新结构化数据 |
| 地图分支头像采样线程 | `PortraitMonitor` | 神庙 3:08～3:19、撕裂 2:58～3:10 和 3:58～4:10 按截图时间戳去重，锁内复制、锁外匹配 | 主线程读取状态与起落事件快照 |
| 小地图红点 worker | `MinimapRedDotDetector` | 按监控规则分析共享截图 | 地图分支查询窗口结果，熔火危机订阅连续观测 |
| 死亡摇篮识别线程 | CradleOfDeathMapHandler | 消费原生面板裁片并确认加时 | 主线程先消费阶段事件，再按游戏秒刷新波次 Toast |

线程安全规则：

- `GlobalState.latest_screenshot`、时间戳和缩放信息在 `screenshot_lock` 下读写。
- `GlobalState.latest_malwarfare_native_screenshot` 与标准帧在同一把锁、同一时间戳下交换；客户端区原生 shape 始终记录，精确 3840×2160 时保留原生帧。几何获取失败会更新截图状态时间戳，使 Handler 能清除旧结果。
- 识别器应在锁内复制截图，随后释放锁再做耗时计算。
- `EnemyCompositionRecognizer` 是被动 update 组件，由已有视觉识别循环中的 `EnemyCompositionScheduler` 调用；它不创建自己的后台线程，且只在 tooltip 连续确认后执行 OCR。
- `EnemyCompositionScheduler` 只发出 panel-found、确认和 expiry 回调/Qt signal，不直接操作 `MessagePresenter`；同一连续 panel 序列只发一次 panel-found。`EnemyCompositionNotifier` 在 Qt 主线程拥有独立 presenter，以 generation 隔离旧 timer，并在 reset/shutdown 时清理。
- 后台线程不能直接修改 Qt 控件。
- 退出时先设置 `state.app_closing`，再停止识别器和专用 handler，最后关闭数据库连接和 Qt 窗口。

## 4. 核心组件

### 4.1 进程与 UI 装配

主窗口右上角的 `lock_anchor` 只负责布局。`ControlWindow` 是主窗口拥有的独立 `Qt.Tool` 顶层窗口，按占位控件的 `mapToGlobal()` 坐标定位，随主窗口移动和显隐。Windows 鼠标穿透只应用到主窗口，锁按钮始终可点击。`ControlWindow` 创建时读取 `START_LOCKED`（默认解锁），由 `AppRuntime` 同步主窗口的鼠标穿透状态。运行期间鼠标和全局快捷键统一由 `toggle_lock()` 切换，不回写启动偏好。保存启动偏好不改变当前锁定状态。

`src/main.py`

- 初始化运行环境、日志、DPI 与字体。
- 创建 `QApplication` 和 `TimerWindow`。

`src/qt_gui.py`

- 维护 `TimerWindow` 及其 Qt 信号。
- 保留识别结果的 Qt 信号槽、公开兼容入口、窗口/鼠标/显示事件和少量直接交互。
- 分发 `update_map`；将 `reset_game_info`、显式退出和窗口关闭清理同步委托给 `AppRuntime`。
- 保留地图/版本选择的 Qt 槽入口、快捷键信号入口、设置入口、识别入口和安全退出，具体协调委托给组合式控制器。

`src/app_runtime.py`

- 普通组合类 `AppRuntime` 只在构造时保存 `TimerWindow` 引用，不作为 Qt parent，也不另存组件或退出标志。
- 按既有顺序装配数据库、配置、识别器、UI、定时器、快捷键、提醒器、游戏检查线程、控制窗和初始地图。
- 承担原对局重置流程，并分别保留显式 `safe_exit` 与实际窗口 `closeEvent` 的清理范围、顺序和异常边界。
- 所有组件和可变状态继续由 `TimerWindow.xxx` 持有，所有 Qt 连接继续指向窗口槽或原回调。

`src/recognition_controller.py`

- 在原启动阶段按用户总开关装配可选的敌方组成 OCR provider、matcher、recognizer 和 scheduler；启动时关闭不会加载 OCR model。
- 集中处理运行时启停：关闭时 reset、从共享 perception loop 卸载 scheduler 并隐藏 notifier，重开时复用已有 provider 或按需首次初始化；已确认的 `GlobalState.enemy_composition` 不因设置切换而清空。
- 过滤敌方组成的 feature disabled、stale generation、OCR unavailable、已确认、过期和退出阶段事件，再同步转发给主线程 notifier。
- 按原顺序协调敌方种族、当前地图重载、已有突变状态与新突变结果。
- 不拥有 Qt 信号、线程或定时器；`enemy_composition_*` 实例仍由 `TimerWindow` 持有，识别器启停、新局重置与退出清理由 `AppRuntime` 按原生命周期驱动。

`src/settings_window/settings_controller.py`

- 在原启动阶段加载 `settings.json` 对 `src/config.py` 的覆盖。
- 协调设置窗口的复用、模态显示、全局快捷键暂停/恢复和既有即时刷新范围。
- `TimerWindow.settings_window` 只指向当前会话。设置对话框结束时释放布局预览资源，`exec_()` 返回后由控制器清空引用并调用 `deleteLater()`，避免已隐藏的子窗口随主窗口长期驻留。退出期间不重新打开设置或恢复快捷键。

`src/settings_window/alert_layout_editor.py` 和 `alert_layout_overlay.py`

- 设置页维护独立布局草稿。预览读取同一把 `screenshot_lock` 保护下的帧副本、本局标识和原生尺寸。释放锁后将画面等比放入画布，鼠标坐标先扣除留边和抓取偏移，再换回客户区物理像素。截图不可用时提供三档模拟画面。
- 实景编辑层是设置对话框拥有的临时模态窗口，拥有独立的草稿副本和局部按键处理。确认只回填设置页，取消、窗口失效或局内重置丢弃实景副本。外层设置会话继续负责快捷键暂停与恢复。
- 对局重置会清除旧截图并保留设置页草稿。结束设置会话时，编辑器的 `shutdown()` 可重复调用，释放截图、背景、示例和描边标签缓存。实景层返回时停止定时器并安排延迟销毁，正在退出时跳过回填和窗口激活。

`src/ui/map_selection_controller.py`

- 协调地图搜索过滤、关键词 DAO 查询、30 秒搜索清空和版本快捷键轮换。
- 处理 `update_map` 的自动选图分支，并保留原有同步地图加载次数。
- 版本按钮和地图下拉框仍连接 `TimerWindow` 的槽，确保 `map_loader` 可通过 `window.sender()` 判断事件来源。

`src/ui_setup.py`、`src/ui/`

- 创建主窗口控件、表格、菜单、按钮和布局。
- `ui_setup.py` 还会创建 `MutatorManager`，因此它不只是纯布局文件。

解锁时，`DragGrip` 在时间栏右端提供拖动热区，鼠标事件传递给主窗口。若空间不足以保留完整倒计时区域，点阵改放底栏右端并省略字标。

底栏的 `CommanderPicker` 在主线程每 200 ms 同步指挥官头像，即使游戏时间为空也会刷新。双排选择面板通过 `set_player_commander(..., manual=True)` 选择或取消本局指挥官。

底栏右端的 KeiFrame 字标从 `resources/icons/keiframe.png` 原尺寸加载，不接收鼠标事件。创建底栏时若按钮右侧空间不足或图片不可用，则省略字标。

### 4.2 游戏状态服务

`src/game_state_service.py` 包含单例 `GlobalState` 以及两个主要循环：

- `process_game_data()` 请求 `/game/` 和 `/ui/`，更新游戏时间、游戏 ID 和是否在局内；新游戏时尝试从玩家列表识别地图。
- `screenshot_scheduler()` 用 Win32 client rect 精确定位活动 SC2 客户端区，用 `mss` 截图并转换成 BGR；既有共享帧仍按宽度标准化到 1920 像素，同时记录原生 shape；原生 shape 为 3840×2160 时在缩放前另存原生帧。

新游戏通过玩家列表的 JSON 哈希识别。检测到新局后，后台线程发出 `reset_game_info` 和可选的 `update_map` 信号，主线程负责清理与切换。

### 4.3 时间分发

`src/game_time_handler.py` 是主线程中的统一时间分发器：

- 格式化并更新游戏时间标签。
- 每个新的整数游戏秒检查突变、标准地图事件、地图版本、种族/突变识别进度、神器、补给和自定义倒计时。
- “净网行动”例外：其 OCR 数据刷新与游戏秒不同步，因此每次 Qt timer tick 都可处理最新倒计时。
- 使用 `_last_dispatch_game_second` 避免同一游戏秒重复执行普通逻辑。

### 4.4 地图层

`src/map_handlers/vermillion/`

- `map_loader.handle_map_selection()` 和 `timeline.Schedule` 通过 `wave_text.py` 按基准秒和新旧两套内置文字识别波次，保留 1:00 说明及自定义行。随包数据库的 14 条内置波次使用目标和进攻方式短文案。读取旧库只转换显示，不回写。前八波无法唯一匹配或有重复内置行时沿用标准调度。标准表的内置行用 `EVENT_ALERT_ROLE` 保存完整提示，供 `MapEventManager` 使用，换行与缩写只影响表格。
- 动态表和弹窗按波号共用目标、进攻方式及完整说明。仅当前预测行显示波号和时间窗口。加时每次只生成下一波，超出数据库已有资料后继续显示目标和方式，兵力、声音与英雄字段留空。
- `handler.VermillionMapHandler` 由窗口持有。仅在局内、有游戏 ID 和时间且选中熔火危机时订阅。主线程每轮定时器先消费已到确认秒的本局观测，再用同一份快照刷新表格和提醒。有新证据时允许同秒更新。动态模式跳过标准管理器的逐行扫描，避免旧时间再次触发或抢占滚动。重载同图保留监控与已播状态，换图、换局、退出时撤销本图订阅并清空局内状态。
- `timeline.py` 以独立行标识区分普通事件和波次，当前波按可用宽度显示预计时刻和窗口。黄色倒计时在窗口开始时切换为「待出现」。`event_manager.py` 用稳定的 `map_event_tvp_<波号>` 更新预告，沿用地图提醒阈值、警告音、风暴英雄与注意单位。等待和确认提示使用普通颜色，静音且不闪烁。
- 开启 `VERMILLION_WAIT_PERSISTENT` 时，等待提示在新增 `CONFIRMED` 行时转为「已发现第 N 波」，从处理确认的游戏秒起保留 `VERMILLION_WAIT_SECONDS` 秒，设为 0 则立即收起。关闭开关时，秒数只用于首次进入本波 `WAITING` 后的等待提示。超时未确认不显示发现提示。同图重载和分兵补充不重启计时，确认提示与下一波预测独立。

- `minimap_ping_tracker.py` 的 `MinimapPingTracker.start_continuous_monitor(game_id)` 返回本次会话 ID。后台线程只处理该局的新帧，按区域跟踪首见、移动、离开和空帧。截图失效、采样时钟缺失或帧间隔超过 0.75 秒中断覆盖，恢复时已有的点须先离开或消失。采集时钟不参与波次计算。
- 调用方用 `drain_observations(id)` 按顺序取出事件，再用 `tracker.geometry.candidate(event)` 筛选。队列默认最多 128 条，合并同一轨迹的移动，优先丢弃移动或空帧，关键证据丢失时显式报告中断。`stop_monitor(id)`、`reset()` 和 `shutdown()` 仅撤销自身订阅并清空队列。旧回调不能写入新会话。
- `observations.py` 的 `SpawnFilter` 按未平滑首见中心过滤西、东北、南、东南四个区域。默认采用 264×259 内框、上下留边、世界坐标 20 格搜索半径，支持调整内框偏移与无留边模式。
- 熔火危机通过 `subscribe_diamonds()` 接收带实测核心的菱形及占用信息。每个区域用通用 `DiamondPair` 验证首亮，最多保留一条活动轨迹。已有核心或短暂遮挡时保持同一轨迹，连续缺失至少 0.15 秒后释放。`ping_shapes.py` 仅为旧回放脚本适配返回格式。
- 监控会话只保留最近 2048 条采样诊断记录，不保存图像。当前波转为「未确认」时按窗口汇总并写一条 WARNING，包含最近 12 条识别或中断记录。INFO 级别可查看首亮坐标、半径、确认依据和拒绝原因。
- `VermillionWavePredictor.advance(game_second, observations)` 接收本局单调游戏时间和本轮新增的 `SpawnCandidate`，返回不可变的 `WaveSnapshot`。调用方负责空间筛选、区分新亮起与持续脉冲，并在换局时调用 `reset()`。同一次亮起重投须沿用相同的 `observation_id`。候选按首见时间处理，允许同一秒再提交确认结果。
- `timing.py` 分开维护计划偏差估计、可行区间和可见时间。前两波仅校准延迟。第 3～8 波按累计偏差符号约束计划窗口，历史不足时保留多种可能。加时以第 8 波触发与 25:00 两者较晚者为起点，每 120 秒一次，漏波不改变节拍。
- `predictor.py` 保留有歧义的候选，按时间和位置组合判断第 4 波分兵，最多累计一次。先消费已送达的证据，再检查完整时段、可见延迟及确认余量。超过预测窗口本身不会推进波次。漏检行标为未确认，不补记实际时间。算法不依赖 Qt、截图、DAO 或全局状态。
- `VERMILLION_WAVE_SHORTCUT` 按下时通过 Qt 信号请求补记，主键松开后才能再次触发。Handler 先处理红点和超时，当前波未推进时才调用 `confirm_manual()`。手动时间参与后续预测，但不校准前两波的红点延迟。补记后忽略首见时间不晚于补记后 2 个游戏秒的红点。

`src/map_handlers/IdentifyMap.py`

- 根据玩家数量和特定槽位的多语言单位名识别地图。
- “净网行动”保留标准 6 人规则；编辑器测试局仅在 ID、类型、名称和顺序同时匹配已观测的五人签名时命中。

`src/map_handlers/map_loader.py`

- 响应地图或版本选择。
- 从 `maps.db` 加载事件并填充表格。
- 为普通地图创建 `MapEventManager`。
- 为“净网行动”创建 `MapwarfareEventManager` 和 `MalwarfareMapHandler`。
- “虚空撕裂”和“往日神庙”使用 A/B 版本按钮，“机会渺茫”使用神/人虫按钮。

`src/map_handlers/map_event_manager.py`

- 比较当前游戏秒与表格中的地图事件。
- 标记过去和下一事件，滚动表格。
- 在配置的提前量内创建或移除 Toast。
- 通过共享 `EnemyCompositionUnitAdvisor`，只根据 army 列和当前确认的敌方组成追加可选注意单位。

`src/map_handlers/malwarfare/`

- 事件管理器保持节点和剩余时间语义不变，只根据 army 列和当前确认的敌方组成，通过共享 `EnemyCompositionUnitAdvisor` 追加可选注意单位。
- 正式 Handler 把标准化完整帧传给同目录的 production Runtime API，自身保留 UI profile/颜色探测、25 秒规则、暂停历史时间、单调保护和重定位状态机。
- Handler 从同一截图事务的原生 shape 选择最近的 1920/2560/3840 Runtime；等距时选较小宽度。三套模型在 Handler 创建时加载并由 Router 缓存，切换分辨率只重置坐标及业务历史，不重复加载模型。旧 `enable_malwarfare_3840_runtime` 字段不再参与中文选型。
- 3840 frozen Bundle 的正式验证范围仍只有 `Normal` UI profile；KeiFrame 非冻结适配层复用 2560 的六组纵向偏移，在 Canonical 帧上裁出与 Normal 完全同尺寸的 Count/Time/Paused ROI，再调用同一套冻结纯推理。Handler 的共享候选扫描先用 Green/Blue/Orange HSV 探针筛选，再以对应 Count Presence 唯一确认；低分 raw prediction 不算有效 Count，`Count=0` 保留合法语义，多颜色或多 Profile 歧义保持未知。逐 Profile 的 Count/Presence/score 和独立 Time/Paused 结果保存在诊断快照中，运行日志只输出限频摘要；确认后的结果继续进入同一个 25 秒、暂停历史、重定位和单调保护状态机。除 Normal 外均不得据此宣称冻结模型正式支持。
- 开发诊断可在构造 Handler 时显式传入 `diagnostic_ui_profile_override="Normal"` 和 `diagnostic_count_color_override`；覆盖值只用于验证接入，不根据模型预测猜测颜色，也不会把 `Count=None` 发布为可信结果。
- 3840 Runtime/manifest/model 初始化失败会明确报错；单帧执行失败会丢弃该帧，均不回退到 2560 模型。
- `[RuntimeDiag]` 到 `[EventDiag]` 的限频日志覆盖运行路径、地图选择、截图、Handler、原始识别/发布和事件管理器入口；正常路径使用 `DEBUG`，只有几何/分辨率失效等导致功能降级的非预期情况才使用 `WARNING`，默认不会录制视频或逐帧刷屏。
- `malwarfare_map_handler_legacy.py`、`malwarfate_ocr_processor.py` 和 `en_*` 模板保留在原路径，仅供英文路由使用。中文旧模板识别与未参与推理的 3840 Time Candidate-v4 归档到 `archived/`；3840 清单仅校验现行运行时文件，事件管理器和对外结果 contract 不变。

`src/map_handlers/map_variant_auto_resolver.py`

- 共享检测器在 1920 宽标准截图的小地图上跟踪小红点及高亮菱形收缩，同一轨迹只计一次。“虚空撕裂”按截图游戏秒采样，含窗口首尾。3:00～3:10 检查“虚空撕裂-A”，以 264×259 小地图的 x=125 为固定分界，红点核心框须完整落在右半区 (125, 0, 264, 259)。已确认红点与新头像框同时出现或头像不可用时可提前选 A，单独的已确认红点在窗口结束后选 A。
- 撕裂首段启用 `track_absence`。检测器按截图时间戳去重，使用全小地图灰度标准差至少 8 检查画面有效性。空帧统计与首波识别共用右半区，区域内的红点候选、菱形或孤立亮红核心都会阻止提前推断。有效空帧间隔超过 0.75 现实秒时重新累计。3:00～3:10 每秒均有空帧，且至少 9 个游戏秒各有两帧以上，无连续至少三个游戏秒的新头像框时，解析器在窗口结束后选 B。切图当秒跳过标准事件检查，通常 3:11 已切换，默认 3:30 开始提醒。
- 首段仍未确定分支时，4:00～4:10 检查“虚空撕裂-B”。核心框须完整落在左侧 (2, 94, 108, 189) 或上方 (125, 3, 173, 57) 中的一个区域。沿用红点确认时机，此段结束时连续至少三个游戏秒的新头像框也可单独确认 B 分支。每段提前两秒预热以排除旧对话，两段间清空轨迹和头像状态，复用模板。选定分支后停止本局后续判定，两段均无有效证据则保留当前选择。
- “往日神庙”在 3:10～3:25 观察首波出点，也接受该处两张新截图中的邻近亮红菱形。检测线程使用 game_state_service 随截图保存的 6119 游戏秒。游戏时钟超过 1.25 秒未前进时跳过该帧。短间隔内 6119 跳过一个整数秒可继续跟踪。有效采样相隔超过 0.75 秒时重新建立轨迹和首见区间，已逐秒观察到的早段空帧仍可用于判断覆盖。
- 神庙红点从最后空帧到首见的区间落在 3:14～3:18（含 3:13 到 3:14 特例）支持 B，落在 3:20～3:24 且早段覆盖充分支持 A。跨 3:19 时若无强头像，按确认的敌方种族复核，神族 B/A 参考 3:15、3:20，人虫参考 3:18、3:23，各容许一秒。
- 头像按每秒最后有效状态聚合，缺测打断连续性。3:10～3:14 连续在线至少 3 秒且排除 3:08～3:09 旧对话时支持 B。早段覆盖至少 3 秒、连续在线至多 2 秒，且 3:15～3:19 新起框连续至少 3 秒时支持 A。无框不能推断 A。
- 强头像 A/B 分别计 2.5/2 分，确认红点计 1.5 分，弱头像计 0.5 分，弃权计 0 分。分差至少 0.5 才选高分分支。早到的红点等到强头像形成、头像明确不可用或 3:19 结束。无红点等到 3:25 结束。强证据冲突时提示并按头像选择。INFO 记录红点区间、覆盖、种族、头像三个时段的覆盖和连续秒数、起落事件、权重、分数及原因。
- 用户手动切换版本后，本局禁用自动分支，避免系统覆盖明确选择。

### 4.5 识别层

`src/game_readers/` 的主要组件：

- `mutator_and_enemy_race_recognizer.py`：模板匹配敌方种族和突变图标。
- `enemy_composition_recognizer.py`：在共享截图上检测敌方组成 tooltip，收集标题 crop 并通过 OCR/匹配确认 canonical English 名称；由 `RecognitionController` 在 `AppRuntime` 保留的原启动点装配，并由 `EnemyCompositionScheduler` 接入已有视觉识别循环。
- `enemy_composition_catalog.py`：生产使用的 19 条 canonical English、已验证中文名、种族和 aliases 的唯一来源。
- `enemy_composition_unit_advisor.py`：启动时一次性读取 `resources/enemy_comps/*.csv`，为英文/中文组成名建立同一份 t1~t7 注意单位 lookup；只消费确认后的状态，不参与 OCR，并在总开关关闭时统一返回无增强结果。
- `ppocr_opencv_provider.py`：使用主发布目录 `resources/ocr/ppocrv5/` 中的 PP-OCRv5 recognition model，通过 OpenCV DNN 在进程内只初始化一次；缺少 model/dict 时只禁用敌方组成识别。
- `ocr_provider.py`：提供与识别器解耦的 OCRProvider 接口；其中的 RapidOCR provider 和 Tesseract provider 仅用于 benchmark、开发测试和回归比较，不进入生产装配。
- `white_supply_recognizer.py`：从白色 UI 数字读取当前/最大补给。截图服务在缩放前复制三档尺寸的原生人口裁片，并在同一把 `screenshot_lock` 下与原生尺寸、标准截图更新。`SupplyNotifier` 释放锁后按游戏语言选择独立的 V3 字形质心模型，再按原生宽度选参数。模型缺失、拒识或原生裁片丢失时不猜读；仅对三档以外的已知英文客户端尺寸保留标准帧滑窗模板路径。
- `dialogue_portrait_detector.py`：用 `resources/templates/dialogue_portrait/portrait_templates.npz` 匹配 16:9 画面左侧头像框的四边 Sobel 梯度。跳过菜单和黑屏，连续两帧达到 0.45 确认出现，连续三帧不超过 0.30 确认消失。
- `bright_diamond.py` 是时间窗口与连续观测共用的高亮红点识别入口。`analyze_diamonds()` 在标准小地图上提取亮红色（HSV 的 V 至少 140），识别独立小核心及高度为外圈 55%～78% 的内层菱形。水平裁切时利用垂直跨度和可见斜边定位。内框亮像素不足千分之一且有足够亮的蓝绿参照时补偿亮度，补偿后只接受带大菱形核心的首亮。只读 `DiamondFrame` 提供核心、菱形和占用判断。9×9 邻域只有 3～7 个红像素时，至少一个须落在中心 5×5 内。
- `DiamondPair` 统一跨帧收缩判断。初始半径至少 14 像素，半径收缩至少 3 像素且不少于 15%，中心偏移至多 8 像素。大菱形首亮后 0.75 秒内可由同区域、距首见中心至多 4 像素的黏连菱形或连续两帧紧凑小核心补确认，两次小核心位移至多 3 像素。连续采样时，常规收缩可延至首亮后 1 秒，延长期中心偏移限 4 像素。
- `minimap_red_dot_detector.py` 的时间窗口保留旧版小红点、等待核心出现的破碎外圈和神庙局部双帧规则。核心框模式要求实测核心完整落区。连续订阅 `subscribe_diamonds()` 在同一 worker 分发只读识别结果、捕获时间、截图游戏秒和游戏 ID，同一内框的订阅共享一次分析。`subscribe_frames()` 兼容原始图像订阅。两种订阅在 (27, 807) 的 264×259 裁片右侧多取 16 像素，普通窗口仍单独使用原区域。截图锁只保护读取和复制，识别、分发在锁外执行。
- `cradle_of_death_countdown_recognizer.py` 为旧版离线模板调试器保留导入入口。死亡摇篮识别与提醒代码集中在 `src/map_handlers/Cradle of Death/`。

识别器依赖 `resources/templates/`，其输出应是结构化数据而不是 UI 操作。

### 4.6 提醒与展示

`src/event_managers_and_notifiers/`

- `countdown_manager.py`：用户自定义倒计时的选择、并发限制与更新。
- `mutator_manager.py`：突变按钮、数据库时间线与突变提醒；仅为 `AggressiveDeployment` 两个变体按当前确认的敌方组成追加注意单位。
- `map_event_manager.py`：标准地图事件时间线、颜色和 Toast；只从 army 列文本追加可选注意单位。
- 地图 Toast 与突变提醒 manager 各自维护 warning 状态、现实时间 QTimer 闪烁相位和一次性 warning 音效；`MessagePresenter` 只接收最终文字与颜色。
- `artifact_notifier.py`：泽拉图神器提醒沿用配置的就绪检测方式。已就绪后，连续两个游戏秒检测到存活头像且神器区域评分 ≤ -0.20 才确认消失，定时周期或图像模式冷却从首次空闲的游戏秒起算。手动重置时若已有神器，也需确认消失后才等待下一次就绪。
- `enemy_composition_notifier.py`：在主线程维护 `IDLE / RECOGNIZING / FAILED / CONFIRMED / EXPIRED` 展示状态；全部提示无 icon、无声音且为白色。
- `supply_notifier.py`：补给识别、阈值判断和闪烁/声音节流。

`src/presentation_modules/`

- `toast_manager.py`：维护地图事件 Toast 的创建、更新和清除。
- `message_presenter.py`：渲染图标和带描边文字。预览复用无声的 `render_alert()`，正式提醒测量实际内容后才定位显示。
- `alert_layout.py`：纯 Python 计算分组、九宫格锚点、边距和行位置。坐标先相对原生客户区计算，最后由控制器加一次桌面原点。超出画面时临时限制落点，不回写配置。
- `alert_layout_controller.py`：在用户配置加载后、识别器初始化前由 `AppRuntime` 装配。在 Qt 主线程按来源和实例管理有效行。神器、敌方组成和地图分支各占一行，随显示与隐藏收拢。突变保留固定槽位。以 `custom_cd_` 标识可从地图栏分离的倒计时，其余特殊地图事件仍按原有顺序排列。

消息内容、音效、闪烁和过期计时仍归原管理器。更新、隐藏和保存时请求重排，已有 200 ms 主定时器在死亡摇篮更新后检查客户区变化，不依赖整数游戏秒。单纯重排只移动控件。新局和退局清除活动行，两条退出路径都关闭编辑层及控制器，关闭后拒绝迟到更新。
- `sound_player.py`：各线程通过共享 `SoundManager.play()` 提交请求，返回值表示是否入队。Qt 主线程用单个 `QMediaPlayer` 按入队顺序串行播放，结束或失败后继续下一条。启用冷却时同名待播去重，从进入 `PlayingState` 起计算冷却。`force=True` 跳过同名限制但仍排队。局内换图和分支切换保留队列，积压可能导致语音晚于文字提醒。

`memo_overlay.py` 负责地图笔记图片覆盖层，支持临时淡出和持续显示。

`research_overlay.py` 是尚未装配进主程序的独立展示组件。它按调用方传入的客户端物理像素矩形、游戏时间和研发结束时间绘制右上角图标及剩余秒数，不自行计时或确认队列。可通过离线图库工具目录中的预览入口单独验证。

科技录像回放在独立进程的解码线程中运行 `ResearchQueueReader`（只读图库样本、识别单选队列及进度）与 `ResearchTracker`（游戏秒推算、取消及递补）。通过信号将帧和已确认的队首快照交给 Qt 主线程展示。不读屏、不轮询 6119，也不依赖地图或主程序生命周期。

### 4.7 持久化与设置

`src/db/db_manager.py` 提供地图库与突变库的长生命周期 SQLite 连接，DAO 将数据库行转换为业务字典。

当前数据库：

- `maps.db`：`maps`、`map_keywords`、`map_configs`。
- `mutators.db`：`mutator_meta`、`mutator_configs`。
- `enemies.db`：`enemy_composition`；当前 `TimerWindow` 未打开连接。

配置有两层：

1. `src/config.py` 中的默认值。
2. 根目录 `settings.json` 中的用户覆盖，启动时写回同名模块变量。

`ALERT_LAYOUT` 版本 1 使用 `positions` 保存各组的 `anchor_mode`、`anchor`、`dx`、`dy`，使用 `follow` 保存成员归属，独立项为 `null`。新安装使用默认锚点，旧文件缺字段的组按原 X/Y 读取。设置页和启动路径均按完整布局快照加载。未知版本保留原值并停用布局编辑，其他设置仍可保存。

设置保存先把 JSON 写到同目录临时文件，必要时同步关键词，最后替换目标文件。关键词和 JSON 分属不同存储，替换失败时会提示已提交的关键词更新。设置窗口还能直接修改地图/突变数据库。Excel 导入采用“删除导入对象的旧记录，再批量写入新记录”的覆盖语义。

## 5. 主要运行时流程

### 5.1 新游戏与地图加载

```text
6119 /game/ 玩家列表变化
  -> game_state_service 生成新 game_id
  -> progress_signal: reset_game_info
  -> IdentifyMap 根据玩家槽位识别地图
  -> progress_signal: update_map
  -> TimerWindow 切换下拉框
  -> map_loader 从 maps.db 读取时间线
  -> 创建普通或特殊地图管理器
```

`TimerWindow.handle_progress_update()` 将 `reset_game_info` 同步委托给 `AppRuntime`；后者会重置突变/种族识别器、敌方状态、自定义倒计时、地图分支解析器、神器、补给和所有 Toast。新增跨局组件必须加入此链路。

### 5.2 标准地图提醒

```text
6119 displayTime
  -> GlobalState.game_time
  -> Qt timer 调用 update_game_time
  -> 新整数游戏秒
  -> MapVariantAutoResolver 可选地解析地图版本
  -> MapEventManager 比较当前秒与地图时间线
  -> ToastManager / SoundManager 展示提醒
```

标准地图事件、部署突变和“净网行动”事件在构造提醒文本时读取最新的
`GlobalState.enemy_composition`，通过共享的
`EnemyCompositionUnitAdvisor` 做内存 lookup。组成尚未确认、没有匹配资料、tier
为空或同一文本包含多个 tier 时，原始提醒照常显示且不追加内容；后续正常刷新
会自动使用新确认的组成。

### 5.3 画面识别提醒

```text
mss 捕获 SC2 窗口
  -> BGR 共享截图 + timestamp + screenshot_lock
  -> 各识别器复制最新帧
  -> 模板匹配 / ROI 分析 / 多帧确认
  -> 结构化识别结果
  -> 主线程状态机或 notifier
  -> MessagePresenter / Toast / 声音
```

```text
敌方组成 tooltip 的共享截图
  -> Mutator_and_enemy_race_recognizer perception loop
  -> EnemyCompositionScheduler 在首个真实 panel frame 发出 PANEL_FOUND
  -> Qt 主线程显示“正在识别中”，从此刻开始 8 秒 UI attempt timeout
  -> recognizer 被动收集连续 title crop
  -> tooltip 确认后执行 OCR 与 race 限定匹配
  -> canonical English composition
  -> GlobalState.enemy_composition（仅 CONFIRMED 写入）
  -> enemy_composition_confirmed_signal
  -> Qt 主线程直接把状态替换为中英文组成名（白色、5 秒、无声音）
```

用户从未 hover、只有敌方种族确认、scheduler 启动或 recognizer 处于
`SEARCHING` 时不产生展示。单次 UI attempt 超时只把提示替换为悬停重试，
不会写入失败事实或停止 recognizer；必须等待 tooltip 消失后再次真实出现才会
产生新的 `PANEL_FOUND`。recognizer 在游戏时间大于 300 秒后进入既有 expiry，
此时 notifier 静默隐藏状态而不提示继续悬停。

### 5.4 净网行动

```text
SC2 客户端区原生 BGR 帧
  -> 始终生成既有 1920×1080 标准共享帧
  -> 原生 shape 宽度最近匹配 1920 / 2560 / 3840
  -> Handler 等比适配到共享 1920×1080 坐标系
  -> Runtime Router 调用对应缓存模型；精确 3840 继续保留原生帧诊断路径
  -> 最新节点 n、倒计时、暂停状态
  -> game_time_handler 每 200 ms 读取
  -> MapwarfareEventManager 按节点和剩余时间匹配事件
  -> Toast 提醒
```

### 5.5 死亡摇篮

地图选为“死亡摇篮”、游戏语言为中文或英文且局内时间超过 1:00 时，截图线程按当前 Handler 的语言在缩放前裁取右上角面板，连同采样时的游戏秒交给后台线程。Handler 按语言加载对应的标题和字形模型，切换语言时重建。后台线程跳过红闪期间的无效帧，用每次有效采样的「游戏秒 + 剩余秒」得到预计到期的游戏秒。读数回升且到期时间推迟 420～540 秒时记录候选，再经两个后续游戏秒的有效读数确认，以首次读到跳变的游戏秒作为阶段起点。主线程取消旧阶段剩余波次，在标准 DB 时间线刷新后更新偷车 Toast。同图重新装载 DB 时保留偷车波次的警告音播放状态。

主线程每次更新偷车波次后，查询当前阶段尚未到达的最近一波，按目标游戏秒与当前游戏秒之差刷新与净网共用的黄色 `countdown_label`。该显示覆盖整个等待期，独立于 30 秒 Toast 提醒。无后续波次或停止追踪时清空并隐藏标签，同图重载时保留显示。

## 6. 生命周期

### 地图切换

- 清除当前 Toast。
- 根据地图类型切换事件管理器。
- 离开“净网行动”时停止其 handler。
- 重建表格列和地图事件数据。
- 手动版本选择会禁用本局自动分支。

### 新局或离局

- 后台服务发出 `reset_game_info`。
- 调用 `shared_sound_manager.reset()` 停播并清空队列和冷却记录，忽略旧播放回调。
- 清除识别确认、倒计时、提醒和地图分支状态。
- 清除地图 Toast 与突变提醒 manager 的 warning 闪烁状态和定时器。
- 清除敌方组成识别器及 `GlobalState.enemy_composition`。
- 清除 `EnemyCompositionNotifier` 的当前 overlay、attempt/failure timer generation 和本局已提示标志；下一局保持 `IDLE`，等待新的真实 `PANEL_FOUND`。
- 下一次地图识别重新加载时间线。

### 应用退出

两条关闭路径均调用 `shared_sound_manager.shutdown()` 停播、释放播放器并拒绝新请求。

- 托盘或菜单调用 `TimerWindow.safe_exit()`，同步委托 `AppRuntime.safe_exit()`。该路径使用 `_safe_exiting` 防重入，设置 `state.app_closing`，停止主 timer，并按原顺序清理 Toast、manager、地图 handler、识别器、notifier、倒计时、热键、托盘和控制窗，关闭数据库后调用 `QApplication.quit()`；中途异常会停止后续清理并恢复 `_safe_exiting`。
- 窗口关闭事件调用 `AppRuntime.cleanup_on_close()`，随后无论清理是否失败都进入父类 `closeEvent`。该路径保留可选 `global_listener` 清理，但不新增 `app_closing`、主 timer 停止、倒计时/托盘/控制窗/数据库清理或 `QApplication.quit()`。

这两条路径目前并未统一，也不代表已有退出竞态或资源泄漏已解决。任何新增后台组件仍需明确应接入哪条路径。

## 7. 扩展方式

### 新增标准地图

1. 在 `maps.db` 添加地图元数据、搜索关键词和时间线。
2. 如果支持自动识别，在 `IdentifyMap.map_checks` 增加稳定的多语言玩家槽位特征。
3. 添加可选地图笔记、声音或图标资源。
4. 验证地图加载、表格、提前提醒、新局重置和手动选择。

### 新增地图专属动态逻辑

1. 在 `game_readers/` 实现只负责识别的组件。
2. 在 `map_handlers/` 实现状态机或事件管理器。
3. 在 `map_loader` 中按地图创建、重置和关闭。
4. 在 `game_time_handler` 中以合适频率消费结构化结果。
5. 在 `AppRuntime.reset_game_info` 与相应退出路径中接入生命周期。
6. 优先为纯状态机编写不依赖 Qt 和真实截图的单元测试。

### 新增提醒类型

1. 把触发条件放在 `event_managers_and_notifiers/`。
2. 复用 `MessagePresenter`、`ToastManager` 和共享 `SoundManager`。
3. 明确提示 ID、自动隐藏、声音冷却和跨局重置语义。
4. 不在识别线程直接创建或修改 Qt 控件。

## 8. 当前技术债与风险

- `AppRuntime` 已从 `TimerWindow` 提取运行时装配、对局重置和退出清理；窗口仍保留 Qt 槽和少量交互，两者的属性契约主要依靠约定。
- 共享 `GlobalState` 简化了读写，但类型与所有权主要靠约定；新增字段必须明确唯一写入者。
- 标准化到 1920 宽只能解决部分分辨率差异，ROI 仍会受纵横比、语言、UI 布局和游戏更新影响。
- 根目录与 `src/` 的依赖清单不一致，开发环境和嵌入式发布环境可能出现版本差异。
- `tests/` 同时包含测试、工具和样本，不能作为一个整体自动发现执行。
- “死亡摇篮”依靠连续观测确定阶段。中途启用或长期看不到面板时可能错过跳变。
- `map_processor.py` 与敌方组成数据存在，但不在当前主数据流中，修改时需先确认保留目的。

## 9. 架构不变量

后续修改至少保持以下条件：

- DPI 初始化早于主要 PyQt UI 导入。
- 6119 或识别失败不会导致 GUI 线程崩溃。
- 后台线程不直接操作 Qt 控件。
- 共享截图始终在锁保护下交换。
- 新局、地图切换和退出不会遗留线程、Toast 或跨局状态。
- 所有运行时资源通过统一路径工具定位，源码和 PyInstaller 目录结构都可用。
- 3840 路由只使用缩放前的原生 shape，不从 1920 标准帧反推来源分辨率。
- 数据库访问经过 DAO，用户本地 `settings.json` 不进入版本控制。
