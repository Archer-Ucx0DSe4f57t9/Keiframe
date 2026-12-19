# 任务计划：读取画面玩家指挥官识别与“当前指挥官”菜单

> 本文档为定稿实施计划，供 Codex 直接执行。开始前请先阅读仓库根目录的 `AGENTS.md`、`README.md`、`context.md` 与 `architecture.md`，并保留工作区已有的未提交修改。

## 1. 目标与边界

- **目标**：当本机 SC2 API `http://127.0.0.1:6119/ui/` 返回的 `activeScreens` 包含 `"ScreenLoading/ScreenLoading"` 时，自动识别屏幕左侧（当前玩家）的合作模式指挥官，并将**指挥官标准英文名**与对应的**玩家种族**静默写入 `src.game_state_service.state`，供其他模块直接使用；同时在主界面右上角菜单中提供“当前指挥官”二级子菜单，支持查看与本局手动修正。
- **后台静默**：默认常驻启用，不在 `src/config.py` 或设置窗口新增开关；识别确认时不弹屏幕覆盖层文字、不播音效、不发送额外 UI 弹窗信号。
- **保护既有未提交修改**：不要修改、回滚或顺手整理以下已有改动文件：
  - `.gitignore`
  - `README.md`
  - `architecture.md`
  - `src/game_readers/minimap_red_dot_detector.py`
  - `src/map_handlers/map_variant_auto_resolver.py`
  - `tests/test_temple_variant.py`

## 2. 状态定义与线程安全接口（`src/game_state_service.py`）

在 `GlobalState` 中新增三个字段（默认值如下）：

- `is_loading: bool = False`：当前 `activeScreens` 是否包含 `"ScreenLoading/ScreenLoading"`。
- `player_commander: str | None = None`：当前玩家指挥官的**英文标准名**（如 `"Nova"`、`"Han and Horner"`）；未识别、非合作加载或已退局时为 `None`。
- `player_race: str | None = None`：由 `player_commander` 联动派生的玩家种族，取值与现有 `state.enemy_race` 一致（`"Terran"` / `"Zerg"` / `"Protoss"`），无指挥官时为 `None`。

提供线程安全的读写辅助函数（内部使用锁保护 `player_commander`、`player_race` 与本轮加载手动锁定标记的同步）：

- `set_player_commander(commander: str | None, *, manual: bool = False) -> bool`
  - 传入合法指挥官英文标准名时，同步写入 `state.player_commander` 与对应的 `state.player_race`（通过 `commander_catalog` 解析）。
  - 传入 `None` 时，同步清空 `state.player_commander = None` 和 `state.player_race = None`。
  - 若 `manual=True`，标记本轮加载会话已被用户手动锁定，本轮后续加载帧不再自动覆盖（直到退局或进入下一局新的 `ScreenLoading` 重置）。
  - 非法指挥官名不写入，返回 `False`。
- `clear_player_commander() -> None`
  - 等价于清空 `player_commander`、`player_race` 并重置本轮手动锁定状态。
- `get_player_commander() -> str | None` / `get_player_race() -> str | None`（可选便捷读取入口；其他模块也可直接读取 `state.player_commander` 和 `state.player_race`）。

## 3. 18 位指挥官标准目录（新增 `src/game_readers/commander_catalog.py`）

风格对齐 `src/game_readers/enemy_composition_catalog.py`，作为 18 位指挥官元数据的唯一来源（Single Source of Truth）。按游戏内选人网格顺序固定定义：

| 网格序号 | `canonical_en`（写入 `state.player_commander`） | `display_zh`（菜单显示） | `race`（联动写入 `state.player_race`） | 素材文件名（`tests/LOADING/Ui_loading_coop_hero_Png/`） |
| --- | --- | --- | --- | --- |
| `1-1` | `Raynor` | 雷诺 | `Terran` | `1-1 Ui_loading_coop_hero_raynor.png` |
| `1-2` | `Kerrigan` | 凯瑞甘 | `Zerg` | `1-2 Ui_loading_coop_hero_kerrigan.png` |
| `1-3` | `Artanis` | 阿塔尼斯 | `Protoss` | `1-3 Ui_loading_coop_hero_artanis.png` |
| `1-4` | `Swann` | 斯旺 | `Terran` | `1-4 Ui_loading_coop_hero_swann.png` |
| `1-5` | `Zagara` | 扎加拉 | `Zerg` | `1-5 Ui_loading_coop_hero_zagara.png` |
| `1-6` | `Vorazun` | 沃拉尊 | `Protoss` | `1-6 Ui_loading_coop_hero_vorazun.png` |
| `1-7` | `Karax` | 卡拉克斯 | `Protoss` | `1-7 Ui_loading_coop_hero_karax.png` |
| `1-8` | `Abathur` | 阿巴瑟 | `Zerg` | `1-8 Ui_loading_coop_hero_abathur.png` |
| `1-9` | `Alarak` | 阿拉纳克 | `Protoss` | `1-9 Ui_loading_coop_hero_alarak.png` |
| `1-10` | `Nova` | 诺娃 | `Terran` | `1-10 Ui_loading_coop_hero_nova.png` |
| `2-1` | `Stukov` | 斯托科夫 | `Zerg` | `2-1 Ui_loading_coop_hero_stukov.png` |
| `2-2` | `Fenix` | 菲尼克斯 | `Protoss` | `2-2 Ui_loading_coop_hero_fenix.png` |
| `2-3` | `Dehaka` | 德哈卡 | `Zerg` | `2-3 Ui_loading_coop_hero_dehaka.png` |
| `2-4` | `Han and Horner` | 霍纳与汉 | `Terran` | `2-4 Ui_loading_coop_hero_hanandhorner.png` |
| `2-5` | `Tychus` | 泰凯斯 | `Terran` | `2-5 Ui_loading_coop_hero_tychus.png` |
| `2-6` | `Zeratul` | 泽拉图 | `Protoss` | `2-6 Ui_loading_coop_hero_zeratul.png` |
| `2-7` | `Stetmann` | 斯台特曼 | `Zerg` | `2-7 Ui_loading_coop_hero_stetmann.png` |
| `2-8` | `Mengsk` | 蒙斯克 | `Terran` | `2-8 Ui_loading_coop_hero_mengsk.png` |

提供查询工具函数（例如 `get_commander_entry(canonical_en)`、`get_commander_display_name(canonical_en, language="zh")`、`get_commander_race(canonical_en)`）。

## 4. 图像识别方案与模型资源

### 4.1 几何对齐与抗背景算法（已离线验证）

- **输入前提**：使用 `game_state_service` 现有方式捕获 SC2 客户区并按宽度等比缩放到 `1920`（`cv2.INTER_AREA`）。
- **纵横比限制**：仅接受缩放到 `1920` 宽后高度接近 `1080` 的画面（例如 `1072 <= h <= 1088`）；非 `16:9` 画面直接跳过并返回无命中，不做猜测。
- **前景窗口限制**：沿用现有 `is_game_active()`，仅在 SC2 为前台活动窗口且未最小化时截屏。
- **立绘渲染几何**：`1200×1200` 透明立绘本身朝右，与左侧玩家视角一致（无需翻转）。在 `1920×1080` 基准帧上，所有 18 位指挥官均固定渲染为 **`1237×1237`**，左上角原点约 **`(-377, 5)`**。
- **共享识别区域（ROI）**：在 `1920×1080` 坐标系下固定取 **`(x1=110, y1=150, x2=420, y2=470)`**（`310×320`，覆盖全部 18 位指挥官的头部与上胸主体，避开边缘裁切、武器远端与底部黑色渐变/名片），匹配时允许 **`±8 px`**（全分辨率）平移容差。
- **消除地图背景干扰**：
  1. 对投影后的透明立绘取严格不透明像素 **`alpha == 255`**，并用约 **`9×9` 椭圆核**向内形态学腐蚀，剔除半透明边缘、发丝与光效。
  2. 将 ROI 与掩膜下采样（如 `4×` 到 `77×80`）后计算 **Masked ZNCC（掩膜零均值归一化互相关）**，对不同地图光照与突变孢子滤镜保持鲁棒。
  3. 预计算零均值单位范数模板矩阵 `T` 与掩膜矩阵 `M`，可用矩阵乘法一次性完成全部 18 位指挥官 × 25 个平移位置匹配（离线实测单帧耗时约 `1.6~2.0 ms`）。

### 4.2 单个 `.npz` 运行时资源

- 运行时路径：`resources/templates/loading_commanders/commander_loading_v1.npz`（参考 `resources/templates/white_supply/supply_zh_v3.npz`）。
- 运行时统一通过 `src.utils.fileutil.get_resources_dir("templates", "loading_commanders")` 解析路径。
- 内容建议保存：
  - `commanders`（按网格顺序排列的 18 个 `canonical_en` 字符串数组）
  - `roi`（`[110, 150, 420, 470]`）
  - `scale_div`（下采样倍率，如 `4`）
  - `ds_shape`（`[ds_h, ds_w]`）
  - `templates`（预归一化零均值模板矩阵）
  - `masks`（二值掩膜矩阵）
  - `mask_counts`（每模板有效元素数）
  - `format`（版本标识字符串，如 `"loading-commander-zncc-v1"`）
- 可在 `tools/` 或 `tests/` 下提供一个**离线生成脚本**（从 `tests/LOADING/Ui_loading_coop_hero_Png/` 生成该 `.npz`），不要把 `tests/LOADING/` 的原始大图打包进发布包。
- **打包兼容**：`build-keiframe.bat` 会自动复制整个 `resources/` 目录（除 `resources/memo/` 特殊处理外），因此无需修改 `Keiframe.spec`。
- **降级保护**：若 `.npz` 文件缺失或加载失败，仅输出一次 `WARNING` 日志，识别器进入不可用状态并始终返回 `None`，绝不影响主程序启动与运行。

### 4.3 阈值与多帧确认（新增 `src/game_readers/loading_commander_recognizer.py`）

- 单帧命中条件：
  - `top1_score >= 0.80`
  - `top1_score - top2_score >= 0.25`
  - （含低方差保护，避免纯黑/渐变加载帧产生数值噪声高分）
  - 参考离线实测数据：20/20 正样本 `top1` 为 `0.9895~0.9980`、`margin` 为 `0.5479~0.7832`；退局负样本 `returning.png` 最高分仅 `0.3550`、`margin` 为 `0.0237`。
- 连续帧确认：
  - 同一加载会话内**连续 3 帧**命中同一指挥官才返回确认结果；中途换图、未命中或低于阈值时清零计数。
  - 提供纯逻辑的 `reset()` 与 `update(frame_1920)`（或 `match_frame(frame_1920)` + `confirm` 状态机），不依赖 Qt 与 6119。

## 5. `game_state_service.py` 集成与生命周期规则

### 5.1 截屏隔离（避免污染局内识别器）

- 现有 `mutator_and_enemy_race_recognizer.py` 与 `malwarfare_map_handler.py` 读取 `state.latest_screenshot` 时**没有**前置判断 `state.is_in_game`。
- 因此在 `game_state_service.py` 中应抽离共用的“抓取 SC2 客户区并缩放到 1920 宽”辅助函数：
  - `state.is_in_game == True`：保持现有 `_capture_game_screen(sct)` 逻辑完全不变。
  - `state.is_loading == True` 且**本轮尚未确认、未被手动锁定、识别器可用**：复用同一 `mss` 实例与 1920 缩放函数抓取帧并直接交给 `loading_commander_recognizer`；**禁止更新** `state.latest_screenshot`、`state.screenshot_timestamp`、`state.latest_supply_crop`、`state.latest_malwarfare_native_screenshot`。
- **无需新增后台线程**：直接在现有 `screenshot_scheduler()`（约 `0.1s` 周期）内按需调用即可；一旦连续 3 帧确认成功并写入状态，立刻停止本轮加载期间剩余时间的截屏与识别。

### 5.2 状态跃迁规则（防止 `reset_game_info` 竞态覆盖）

1. **刚进入读取界面（`previous_is_loading is False and new_is_loading is True`）**：
   - 清空 `state.player_commander = None`、`state.player_race = None`，解除手动锁定标记，并调用识别器 `reset()` 开启新一轮识别。
2. **加载完成进入局内（`ScreenLoading -> activeScreens: []`）**：
   - **保留**已确认或手动指定的 `state.player_commander` 与 `state.player_race`。
   - **`AppRuntime.reset_game_info()` 不要清空 `player_commander` 和 `player_race`**：6119 `/game/` 玩家列表变化经常晚于加载界面，若在 `reset_game_info` 中置空会把刚识别成功的本局指挥官误冲掉。
3. **离开对局（`previous_is_in_game is True and new_is_in_game is False`）**：
   - 立即调用 `clear_player_commander()` 清空上一局的指挥官与玩家种族，并重置识别器状态。
   - 若是退局回主菜单（出现 `returning.png`），不会命中任何指挥官，最终保持 `None`。
   - 若是局内“重新开始任务”，随后的新合作加载画面会重新识别并写入。
4. **手动修正优先级**：
   - 若用户在 `ScreenLoading` 期间通过右上角菜单手动选择或取消了指挥官，则锁定本轮加载会话，不再被本轮剩余帧自动覆盖；退局或进入下一局新的 `ScreenLoading` 时自动解锁。

## 6. 主界面右上角“当前指挥官”二级菜单（`src/ui/main_window_menu.py`）

- **位置与标题**：位于主菜单**第一项**（“神器提醒”正上方），一级标题固定为 **`当前指挥官`**，右侧带子菜单展开箭头。
- **样式**：与现有 `QMenu#mainWindowMenu` 保持一致（深色半透明背景、相同字号/行高/内边距，同步适配 `apply_menu_metrics()`）。
- **二级菜单内容**：
  - 鼠标悬停在“当前指挥官”上时展开子菜单。
  - 按 **`1-1 雷诺` → `1-10 诺娃`、`2-1 斯托科夫` → `2-8 蒙斯克`** 顺序展示 18 位指挥官的**简体中文官方名**。
  - **不显示种族文字或缩写**（不附带 `T/Z/P` 或 `Terran/Zerg/Protoss`）。
  - 每次子菜单 `aboutToShow` 时实时读取 `game_state_service.state.player_commander`：当前指挥官前面打勾（`✓`），其余不打勾且文字对齐；为 `None` 时全部无勾。
- **点击交互**：
  - 点击**未勾选**的指挥官：调用 `game_state_service.set_player_commander(canonical_en, manual=True)`，同时联动更新 `state.player_race`。
  - 点击**已勾选**的当前指挥官：调用 `game_state_service.set_player_commander(None, manual=True)`，取消勾选并置空 `state.player_commander` 与 `state.player_race`。
  - 仅在当前对局周期生效，退局或下一局加载时自动重置。

## 7. 建议变更文件清单

- **新增**：
  - `src/game_readers/commander_catalog.py`
  - `src/game_readers/loading_commander_recognizer.py`
  - `resources/templates/loading_commanders/commander_loading_v1.npz`
  - 离线生成脚本（例如 `tools/build_loading_commander_model.py` 或同级工具目录）
  - `tests/test_loading_commander_recognizer.py`（可覆盖目录、模型匹配、负样本、连续帧确认、状态跃迁与手动锁定）
  - `tests/test_main_window_menu_commander.py`（可选，headless/offscreen 校验菜单顺序、文案无种族、打勾与点击联动）
- **修改**：
  - `src/game_state_service.py`
  - `src/ui/main_window_menu.py`
- **不修改**：
  - `src/app_runtime.py`（保持 `reset_game_info()` 不清空 `player_commander` / `player_race`）
  - `src/config.py` / 设置窗口
  - `Keiframe.spec` / `build-keiframe.bat`

## 8. 验证与验收清单

### 自动验证命令（在仓库根目录执行）

```powershell
python -m compileall -q src
python -m unittest discover -s tests -p "test_loading_commander_*.py"
python -m unittest discover -s tests -p "test_app_runtime.py"
git diff --check
```

测试需覆盖：
- `tests/LOADING/` 中全部 20 张正样本（注意样本文件名为 `1-2 Kerrigen.png`，对应 `Kerrigan`；含诺娃 `1920` / `2560` / `3840` 三档分辨率）全部识别正确且分差裕度充足。
- 负样本 `tests/LOADING/returning.png` 正确拒绝，返回 `None`。
- 非 `16:9` 尺寸帧安全跳过。
- `.npz` 缺失或损坏时安全降级为不可用，不抛未捕获异常。
- 连续 3 帧确认、单帧抖动清零计数、`is_loading` 与 `is_in_game` 状态跃迁、手动选择/取消联动更新 `player_commander` 与 `player_race` 且锁定本轮加载、退局后清空。
- 加载期截屏不改变 `state.latest_screenshot` 与 `state.screenshot_timestamp`。
- 二级菜单顺序、纯中文显示（不含种族文字）、`aboutToShow` 打勾同步、点击切换与取消。

### 需在真实 Windows / SC2 环境中手工验收（无法离线覆盖）

- 实际合作模式读取界面下（`1920×1080` / `2560×1440` / `3840×2160`）能否稳定在约 `0.3s` 内确认写入 `state.player_commander` 与 `state.player_race`。
- 不同地图背景与周突变滤镜下的真实表现。
- 退局返回主菜单时不会残留上一局指挥官。
- 局内“重新开始任务”能否重新识别。
- 加载期间切后台不误截其他窗口画面。
- 主菜单右上角“当前指挥官”子菜单在 100% / 高 DPI 缩放下的显示与悬停体验。
- 如后续打包发布，确认发布目录下存在 `resources/templates/loading_commanders/commander_loading_v1.npz`。
