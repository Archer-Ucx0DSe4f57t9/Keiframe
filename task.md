# 任务计划：笔记按指挥官版本读取 & 修正凯拉克斯中文名

> 本文档为定稿改动计划，供后续执行。开始前请先阅读仓库根目录的 `AGENTS.md`、`README.md`、`context.md` 与 `architecture.md`。
> 后台指挥官识别与底栏选择面板已完成，本轮只调整**地图笔记（Memo）的文件解析逻辑**以及**修正 `Karax` 的中文译名**，不改动指挥官识别算法、模板模型或状态生命周期规则。

## 1. 需求背景与目标

1. **支持指挥官专属笔记（带默认回退）**：
   - 允许玩家在 `resources/memo/` 中按 `{地图名}_{指挥官中文名}.png` 存放指挥官版本的笔记，同时保留默认 `{地图名}.png`。
   - 示例：
     - `机会渺茫_阿巴瑟.png`
     - `机会渺茫_诺娃.png`
     - `机会渺茫.png`（默认回退）
   - 激活笔记（按钮点击临时显示 `temp` 或快捷键 `temp` / `toggle`）时：
     - 优先查找当前地图 + 当前指挥官中文名对应的图片 `{map_name}_{commander_zh}.png`。
     - 若未选择/未识别指挥官，或对应指挥官版本文件不存在，则自动回退到默认 `{map_name}.png`。
     - 若默认文件也不存在，保持现有行为（记录 `WARNING` 日志并直接返回）。
   - 行为示例（假设目录中存在 `机会渺茫.png` 和 `机会渺茫_阿巴瑟.png`，但不存在 `机会渺茫_凯拉克斯.png`）：
     - 当前指挥官为 **阿巴瑟** -> 读取 `机会渺茫_阿巴瑟.png`。
     - 当前指挥官为 **凯拉克斯** -> 回退读取 `机会渺茫.png`。
     - 未选择指挥官（`None`）-> 读取 `机会渺茫.png`。

2. **修正 `Karax` 中文名**：
   - 将所有指挥官名映射中的 `Karax` 中文名从 `卡拉克斯` 修正为 **`凯拉克斯`**。
   - 由于 `src/game_readers/commander_catalog.py` 是指挥官中文名的唯一来源，修正后底栏按钮 Tooltip、双排选择面板 Tooltip 以及指挥官版笔记文件名匹配（`{地图名}_凯拉克斯.png`）会统一使用 `凯拉克斯`。

## 2. 指挥官中文名映射（匹配后缀来源）

数据来源：`src/game_readers/commander_catalog.py` 中的 `display_zh`。

| 网格位置 | `canonical_en` | `display_zh` | 笔记后缀示例（以“机会渺茫”为例） |
| --- | --- | --- | --- |
| `1-1` | `Raynor` | 雷诺 | `机会渺茫_雷诺.png` |
| `1-2` | `Kerrigan` | 凯瑞甘 | `机会渺茫_凯瑞甘.png` |
| `1-3` | `Artanis` | 阿塔尼斯 | `机会渺茫_阿塔尼斯.png` |
| `1-4` | `Swann` | 斯旺 | `机会渺茫_斯旺.png` |
| `1-5` | `Zagara` | 扎加拉 | `机会渺茫_扎加拉.png` |
| `1-6` | `Vorazun` | 沃拉尊 | `机会渺茫_沃拉尊.png` |
| `1-7` | `Karax` | **凯拉克斯**（修正自“卡拉克斯”） | `机会渺茫_凯拉克斯.png` |
| `1-8` | `Abathur` | 阿巴瑟 | `机会渺茫_阿巴瑟.png` |
| `1-9` | `Alarak` | 阿拉纳克 | `机会渺茫_阿拉纳克.png` |
| `1-10` | `Nova` | 诺娃 | `机会渺茫_诺娃.png` |
| `2-1` | `Stukov` | 斯托科夫 | `机会渺茫_斯托科夫.png` |
| `2-2` | `Fenix` | 菲尼克斯 | `机会渺茫_菲尼克斯.png` |
| `2-3` | `Dehaka` | 德哈卡 | `机会渺茫_德哈卡.png` |
| `2-4` | `Han and Horner` | 霍纳与汉 | `机会渺茫_霍纳与汉.png` |
| `2-5` | `Tychus` | 泰凯斯 | `机会渺茫_泰凯斯.png` |
| `2-6` | `Zeratul` | 泽拉图 | `机会渺茫_泽拉图.png` |
| `2-7` | `Stetmann` | 斯台特曼 | `机会渺茫_斯台特曼.png` |
| `2-8` | `Mengsk` | 蒙斯克 | `机会渺茫_蒙斯克.png` |

## 3. 具体改动方案

### 3.1 `src/game_readers/commander_catalog.py`

- 第 28 行：将 `CommanderEntry("1-7", "Karax", "卡拉克斯", "Protoss", "karax.png")` 改为：
  `CommanderEntry("1-7", "Karax", "凯拉克斯", "Protoss", "karax.png")`

### 3.2 `src/memo_overlay.py`

- 新增纯函数 `resolve_memo_image_path(memo_dir, map_name, commander_name=None)`（便于隔离单元测试）：
  1. 若传入了非空的 `commander_name`（期望为中文 `display_zh`，若调用方已做 `get_commander_display_name(..., "zh")` 映射）：
     - 构造候选路径 `os.path.join(memo_dir, f"{map_name}_{commander_name}.png")`。
     - 若文件存在，返回该路径。
     - 若不存在，记录 `DEBUG` 日志并继续回退。
  2. 回退路径为 `os.path.join(memo_dir, f"{map_name}.png")`，直接返回（交由上层检查是否存在并记录既有 `WARNING`）。
- 修改 `MemoOverlay.load_and_show(self, map_name, mode='temp', commander_name=None)`：
  - 保留 `commander_name=None` 默认参数以兼容原有调用。
  - 在 `toggle` 关闭检查之后，使用 `resolve_memo_image_path(memo_dir, map_name, commander_name)` 解析实际 `memo_image_path`。
  - 其余背景图检查、缩放、居中、定位、动画及 `toggle` 关闭逻辑保持不变。
  - 可在加载成功日志中记录实际加载的文件名，方便排查回退是否符合预期。

### 3.3 `src/qt_gui.py`

- 在 `TimerWindow.show_memo(self, mode)` 中：
  - 保持现有地图名清理逻辑（`current_map.split('-')[0]`）。
  - 读取当前指挥官：
    ```python
    current_commander = game_state_service.get_player_commander()
    commander_zh = get_commander_display_name(current_commander, "zh")
    ```
    （异常时安全回退为 `commander_zh = None`，不阻断默认笔记显示。）
  - 日志中补充当前指挥官信息：`f"触发 Memo 显示: 地图={current_map}, 指挥官={commander_zh or '未选择'}, 模式={mode}"`。
  - 调用 `self.memo_overlay.load_and_show(cleaned_map_name, mode, commander_name=commander_zh)`。

### 3.4 `src/settings_window/tabs.py`

- 更新笔记设置页提示文案（第 91-96 行）：
  - 原文提到“将来可能会加入支持一个地图针对不同指挥官使用不同图片”，改为明确说明支持 `{地图名}_{指挥官中文名}.png`（例如 `机会渺茫_阿巴瑟.png`），不存在时自动回退到 `{地图名}.png`。

### 3.5 `tests/test_commander_picker.py` 与新增 `tests/test_memo_overlay.py`

- **`tests/test_commander_picker.py`**：
  - 第 105 行断言中的 `卡拉克斯` 改为 `凯拉克斯`。
- **新增 `tests/test_memo_overlay.py`**：
  - 使用 `tempfile.TemporaryDirectory()` 创建临时 memo 目录，隔离验证 `resolve_memo_image_path`（及可选 `show_memo` 参数传递）：
    - 同时存在 `机会渺茫.png` 与 `机会渺茫_阿巴瑟.png` 时，指挥官为 `阿巴瑟` 返回指挥官版路径。
    - 不存在 `机会渺茫_凯拉克斯.png` 但存在 `机会渺茫.png` 时，指挥官为 `凯拉克斯` 回退返回 `机会渺茫.png`。
    - 指挥官为 `None` 时返回默认 `机会渺茫.png`。
    - 地图带路线后缀（如 `机会渺茫-人虫`）通过 `show_memo` 清理为 `机会渺茫` 后再匹配指挥官版或默认版。
    - 指挥官版与默认版均不存在时返回默认路径（由 `load_and_show` 沿用原有缺失警告并跳过显示）。
    - `get_commander_display_name("Karax", "zh") == "凯拉克斯"`。

## 4. 变更文件清单

- **修改**：
  - `src/game_readers/commander_catalog.py`
  - `src/memo_overlay.py`
  - `src/qt_gui.py`
  - `src/settings_window/tabs.py`
  - `tests/test_commander_picker.py`
- **新增**：
  - `tests/test_memo_overlay.py`
- **不修改**：
  - `src/game_state_service.py`（沿用现有 `get_player_commander()`）
  - `src/game_readers/loading_commander_recognizer.py`
  - `resources/templates/loading_commanders/commander_loading_v1.npz`
  - `resources/memo/` 现有图片文件
  - `Keiframe.spec` / `build-keiframe.bat`（`resources/memo/` 发布策略不变，仍仅发布 `background.png`）

## 5. 验证与验收清单

### 自动验证命令（在仓库根目录执行）

```powershell
python -m compileall -q src
python -m unittest discover -s tests -p "test_commander_picker.py"
python -m unittest discover -s tests -p "test_memo_overlay.py"
git diff --check
```

### 手工验收（Windows / 实际运行）

- 底栏指挥官按钮与双排选择面板中，`Karax` 的 Tooltip 显示为 `凯拉克斯`（而非 `卡拉克斯`）。
- 在 `resources/memo/` 放入测试图片（例如 `机会渺茫_阿巴瑟.png` 与 `机会渺茫.png`）：
  - 选中/识别为 **阿巴瑟** -> 点击 📝 或按笔记快捷键（`temp` / `toggle`）显示 `机会渺茫_阿巴瑟.png`。
  - 选中/识别为 **凯拉克斯**（无 `机会渺茫_凯拉克斯.png`）-> 自动显示 `机会渺茫.png`。
  - 取消选择指挥官 -> 显示 `机会渺茫.png`。
  - 在 `机会渺茫-人虫` / `机会渺茫-神` 等带后缀地图名下同样按 `机会渺茫` 匹配。
- 设置窗口“笔记 (Memo) 设置”中的说明文字已更新为支持指挥官版本命名规则。
