# KeiFrame

KeiFrame 是一个面向《星际争霸 II》合作模式的 Windows 桌面辅助工具。它读取本机游戏客户端公开的 `127.0.0.1:6119` 状态接口，并结合屏幕截图、OpenCV 模板匹配和 PyQt5 覆盖层，展示地图时间线并提供事件提醒。

本仓库提供 KeiFrame 的源码与开发说明。当前界面和提醒文本主要面向简体中文用户。

> KeiFrame 不修改游戏文件、不注入游戏进程，也不读取受保护的游戏内存。图像识别只处理本机游戏窗口截图。

## 主要能力

- 从 SC2 本机 6119 API 获取游戏时间、玩家列表和游戏内/外状态。
- 根据玩家数据自动识别合作任务地图，也允许手动搜索和切换地图。
- 从 SQLite 时间线加载地图事件与突变事件，显示下一事件并提前弹出提示。
- 识别敌方种族和突变因子；按配置显示图标、文字与音频提醒。
- 可在“自动提示”设置中整体启停敌方特殊单位识别与提醒（默认启用）；启用且 PP-OCRv5 资源可用时识别敌方组成，真实检测到 tooltip 后才显示无声识别状态，成功显示名称，单次超时后提示悬停重试。关闭或 OCR 资源不可用时不会执行该识别，也不显示状态或追加注意单位，敌方种族与突变识别不受影响。
- 提供自定义倒计时、地图笔记、泽拉图神器提醒和补给提醒。神器提醒默认开启，可在“自动提示”中关闭。保存后立即停止检测并隐藏提示，主菜单的本局开关和检测重置快捷键也会停用。
- 中英文白字人口识别各有独立的 V3 字形质心模型，支持原生客户端区 1920×1080、2560×1440 和 3840×2160；其他尺寸的英文界面沿用旧模板匹配。
- 对“净网行动”按游戏语言选择中文 frozen OCR 或英文 legacy OCR；中文根据 SC2 客户端宽度自动选择 1920、2560 或 3840 Runtime。
- “死亡摇篮”在中、英文游戏界面中均可追踪偷车。局内超过 1:00 后，程序读取右上角目标倒计时，确认 7～9 分钟加时后，在游戏时间右侧用黄色显示下一波偷车倒计时，并在剩余 30 个游戏秒时弹出提醒。提前进入下一阶段时切换波次，常规数据库时间线照常运行。
- “往日神庙”结合左侧对话头像框和首波小地图红点的出现时间自动选择 A/B。两项强证据冲突时按头像选择并提示。头像不可用时沿用红点判断，遇到 3:19 分界再按敌方种族复核。
- “虚空撕裂”结合首波红点和新出现的对话头像框选择左右分支。3:00～3:10 确认左线，未确认则等到 4:00～4:10 再检查右线。两段都没有足够证据时保留当前选择。两图均可手动覆盖。
- “熔火危机”的标准表和动态表都先显示目标，再显示进攻方式。例如「交晶点 空」指水晶投放处，「主矿间 陆/空」指双方主矿之间，陆、空都有可能。悬停或查看弹窗可读完整说明。仅当前动态预测行另列波号和时间窗口。进入窗口后，黄色倒计时显示「待出现」，静音弹窗提示目标和「第 N 波随时可能出现」。确认时记录红点首次出现时间，漏检超时后标记「未确认」并继续预测。
- 提供设置窗口、全局快捷键、系统托盘和可锁定的置顶窗口。

## 运行要求

- Windows 10/11。项目依赖 Win32 窗口句柄、全局快捷键、DPI 和屏幕捕获能力，不保证能在 macOS 或 Linux 运行。
- Python 3.10 为当前随项目分发的嵌入式运行时基线。
- 《星际争霸 II》客户端；自动读取对局状态时需要本机 `127.0.0.1:6119` 可用。

## 从源码运行

在仓库根目录使用 PowerShell：

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m src.main
```

必须从仓库根目录启动，项目使用 `src.*` 绝对导入，资源路径也以项目根目录为基准。根目录 `requirements.txt` 是开发环境的宽松依赖清单；`src/requirements.txt` 是另一份版本化清单，两者目前并不完全一致。

首次运行会使用 `src/config.py` 中的默认配置。本地设置由根目录的 `settings.json` 覆盖，该文件属于用户状态并已被 Git 忽略。

主窗口默认解锁。在「常规设置」的「当前游戏语言」下方可选择「启动时界面状态」，保存后下次启动生效。右上角绿色开锁表示可操作，金色闭锁表示鼠标穿透。解锁时按住时间栏右端的双排圆点可拖动窗口，空间不足时圆点移到底栏右端。锁定后圆点隐藏，仍可点击锁按钮解锁。点击按钮或使用快捷键只切换本次运行的状态。

底栏第三个按钮显示当前指挥官。点击按钮可在双排面板中选择头像，再点已选头像可取消选择。手动操作后，本局自动识别不会覆盖你的选择。

将地图笔记放在 `resources/memo/` 下。点击 📝 或使用笔记快捷键时，程序优先读取 `{地图名}_{指挥官中文名}.png`。未确定指挥官或缺少专属图片时，读取 `{地图名}.png`。例如在“机会渺茫-人虫”选择阿巴瑟时，先查找 `机会渺茫_阿巴瑟.png`，再查找 `机会渺茫.png`。

### 设置熔火危机波次提示

如果敌军刚刷在部队旁就被消灭，小地图没亮红点，立即按一次 **Ctrl + Shift + V** 补记当前进攻波。可在「设置 → 快捷键 → 熔火危机补记进攻波」改键。动态表会用当前游戏时间打勾并预测下一波。第 4 波分兵只按一次。请在该波最早可能刷出后、超时前操作，已标为「未确认」的历史行不会被改写。

打开「设置 → 地图提醒」，在「地图搜索别名映射」上方找到「熔火危机波次区间」。同一行的秒数默认是 5 个游戏秒，游戏暂停时不计时。

- 开启「持续提示」（默认）后，等待提示会保留到本波确认或超时。自动识别或手动补记成功后，原弹窗改为「已发现第 N 波」，按「发现后显示」的秒数保留。设为 0 秒则确认后立即收起。
- 关闭「持续提示」后，「等待时显示」控制「第 N 波随时可能出现」的显示时长，最少 1 秒。确认后立即收起。

两种模式下，超时未确认都会直接收起本波提示。提前倒计时和主窗口的「待出现」不受影响。

### 调整游戏内提醒位置

打开「设置 → 提醒布局」，拖动示例文字或旁边的名称。方向键每次移动 1 个游戏画面像素，Shift 加方向键移动 10 个像素。也可以在下方输入 X、Y。点击「自动提示」「地图提醒」「因子提醒」里的位置按钮可跳到对应组。

- 地图事件默认带着自定义倒计时移动。突变、补给各自独立。神器、敌方组成和地图分支共用公共消息栏，同时出现时最多三行，同类内容原位更新。选中具体成员，取消「跟随」即可单独摆放，再勾选可重新归组。
- 自动锚点以离提醒中心最近的九宫格位置为参照。拖到右上角的提醒会保持右边距和上边距。点击九宫格按钮可指定参照点，选择时保留当前落点。靠下放置的消息栏向上展开。
- 未运行游戏也能用 1080p、1440p 或 4K 模拟画面预览。有本局有效截图时可选最近的静态画面。预览不播放声音，截图不会保存到磁盘。
- 有可见的 SC2 窗口时可点「实景调整」。在游戏画面上拖动示例，按 Enter 确认或 Esc 放弃本次实景调整。回到设置页后点「保存」才写入配置。若独占全屏看不到编辑层，可用设置页预览或切换至无边框窗口。

旧设置中的位置继续按游戏画面左上角的像素坐标读取。地图分支提示改为跟随公共消息栏，默认沿用神器坐标。调整某组并保存后，程序在 `ALERT_LAYOUT` 中记录该组的锚点和偏移。字号及行高仍在各自的提醒页设置。

## 项目结构

```text
Keiframe/
├── src/
│   ├── main.py                         # 进程入口、日志、DPI 与 QApplication
│   ├── qt_gui.py                       # 主窗口、Qt 信号槽和兼容入口
│   ├── app_runtime.py                  # 运行时装配、对局重置和退出清理
│   ├── game_state_service.py           # 6119 轮询、截图和共享游戏状态
│   ├── game_readers/                   # 底层画面识别器
│   ├── map_handlers/                   # 地图时间线、分支和特殊地图状态机
│   │   ├── vermillion/                 # 熔火危机小地图连续观测与波次预测
│   │   └── malwarfare/                 # 净网 Handler、事件与 1920/2560/3840 Runtime
│   ├── event_managers_and_notifiers/   # 倒计时、突变、神器、补给和敌方组成提醒
│   ├── presentation_modules/           # Toast、文字覆盖层和声音播放
│   ├── settings_window/                # 设置、校验及 Excel 导入导出界面
│   ├── ui/                             # 主窗口布局与菜单
│   ├── db/                             # SQLite 连接和 DAO
│   └── utils/                          # 路径、日志、DPI、窗口等工具
├── resources/
│   ├── db/                             # 地图、突变和敌方组成数据库
│   ├── templates/                      # 图像识别模板
│   │   └── malwarfare/                 # 净网中文 Runtime 与英文 legacy 模板
│   ├── memo/                           # 地图笔记图片
│   ├── icons/ fonts/ sounds/           # UI 与提醒资源
│   └── enemy_comps/ troops/            # 敌方组成和兵种数据
├── archived/                           # 停用的净网中文 OCR 代码与资源，不进入发布包
├── tests/                              # 单元测试、调试脚本与截图样本
├── config/malwarfare_zh.json           # 净网行动 canonical ROI 与 UI profile
├── python/                             # Windows 嵌入式 Python 运行时
├── Keiframe.spec                       # PyInstaller 配置
└── build-keiframe.bat                  # Windows 发布目录构建脚本
```

更完整的项目语境见 [`context.md`](context.md)，运行时模块和数据流见 [`architecture.md`](architecture.md)。参与开发或使用自动化代理前，请先阅读 [`AGENTS.md`](AGENTS.md)。

## 数据与配置

- `resources/db/maps.db`：地图、搜索关键词和地图事件时间线。
- `resources/db/mutators.db`：突变因子元数据和提醒时间线。
- `resources/db/enemies.db`：敌方组成分级数据；当前主窗口未打开该数据库连接。
- `resources/enemy_comps/*.csv`：已确认敌方组成的 t1~t7 注意单位资料；标准地图、部署突变和“净网行动”提醒管理器通过共享 Advisor 一次性加载，并按英文或中文组成名查询。
- `src/game_readers/enemy_composition_catalog.py`：19 条敌方组成的 canonical English、已验证中文名、种族和 OCR aliases；这是生产识别与展示的唯一 catalog source of truth。
- `resources/templates/`：突变、种族、补给、小地图和特殊地图识别模板。
- 中英文人口模型 `supply_zh_v3.npz`、`supply_en_v3.npz` 随 `resources/templates/white_supply/` 发布。保留其中的 `en/` 用于其他尺寸；旧中文模板位于 `archived/resources/templates/white_supply/cn/`。
- `resources/templates/malwarfare/runtime_1920_2560/` 与 `config/malwarfare_zh.json`：中文“净网行动” 1920/2560 版本化推理资源。
- `resources/templates/malwarfare/runtime_3840/`：原生 3840×2160 frozen Runtime Bundle，Time 使用独立验证通过的 Candidate-v5（Normal-only Centroid NCC + v5 Presence）；包含 manifest、模型哈希和纯推理资源。
- `resources/templates/malwarfare/en_*`：英文 legacy Handler 仍使用的旧模板。停用的中文模板、预处理参数及 3840 Time Candidate-v4 源码和模型见 [`archived/`](archived/README.md)，不随主程序发布。
- 中文 Runtime 依据截图同时记录的客户端区宽度按最近距离选择 1920/2560/3840，等距时选较小宽度；`enable_malwarfare_3840_runtime` 仅保留为旧设置兼容字段，不再阻止自动选择 3840。
- `settings.json`：用户本地覆盖配置，不应提交。

设置窗口支持地图/突变时间线的 Excel 导入导出。文件选择和操作提示沿用设置页的深色主题与简体中文，不随游戏语言切换。导入会覆盖涉及对象的原有数据库记录，修改数据前应先保留对应数据库备份。

## 验证

“熔火危机”的[小地图观测与波次预测模块](src/map_handlers/vermillion/)在局内选择该图时自动启用。默认提前 30 秒预告，沿用地图提醒设置。若自定义时间表无法唯一匹配内置波次，继续使用原表提醒。以下测试覆盖预测、识别、Qt 表格、倒计时和 Toast，无需启动游戏。

```powershell
python -m unittest discover -s tests -p "test_vermillion_*.py"
python -m unittest discover -s tests -p "test_vermillion_minimap.py"
python -m unittest discover -s tests -p "test_vermillion_integration.py"
```

通用红点模块与熔火危机共用菱形识别和跨帧确认。运行 `python -m unittest discover -s tests -p "test_minimap_red_dot_pulse.py"` 检查窗口模式的区域过滤、核心边界与重复计数。

将环境变量 `SC2_PING_RECORDINGS` 指向同时含有 `SC2_20261226_233002.mp4` 和 `SC2_20261226_225926.mp4` 的目录后，运行 `python -m unittest discover -s tests -p "test_vermillion_ping_flash.py"` 可回放首亮片段。前者检查中右侧 6 次菱形收缩，后者按画面逐次标注，检查熔火危机 9 次红点亮起（含分兵）。测试只验证画面识别，不用录像时间预测波次。未设置变量时跳过两项录像测试。

将 `SC2_TVP_FULL_REPLAY` 指向含有 `SC2_20261227_003805.mp4`、`SC2_20261226_225926.mp4` 和 `SC2_20261226_174727.mp4` 的目录，运行 `python -m unittest discover -s tests -p "test_vermillion_continuous_replay.py"` 可逐帧检查三局录像。每局沿用同一条观测流，检查亮起次数、区域和确认时间，另对新录像第 4、6、7 波比较通用窗口和连续观测的确认时间，同时模拟丢失首亮后的两帧。未设置变量时跳过，录像不随仓库分发。

实战出现「未确认」时，可在应用日志中搜索 `TVP wave=`，查看该波窗口到确认截止时的采样帧数、最大帧间隔与近期识别记录。

要复现完整仿真，在仓库根目录运行 `python -B -S -m tests.test_vermillion_simulation`。脚本使用固定随机种子比较 20 万局连续时间样本和每组 2 万局的整秒样本。`-S` 避免第三方同名 `tests` 包遮蔽本地目录。误差和窗口命中率统计第 4～8 波首见前至少 1 秒已有预测的样本，缺少预测的次数单列为 `unavailable`。未确认率按第 1～8 波全部记录计算。仿真不衡量实际截图识别率。

主程序从 `resources/templates/dialogue_portrait/portrait_templates.npz` 加载头像框模板。离线工具重建的模板只写入测试目录。以下命令使用本地的 `ref/`、`pos/`、`neg/` 截图目录，分别重建三族模板、评估全部标注截图和验证防抖等行为。截图不随仓库分发。

```powershell
$portrait = "tests/dialogue box avatar recognition"
python "$portrait/build_templates.py"
python "$portrait/eval_portrait.py"
python -m unittest discover -s "$portrait" -p "test_portrait.py"
```

文档或纯 Python 修改完成后，至少运行：

```powershell
python -m compileall -q src
python -m unittest discover -s tests -p "test_alert_layout_*.py"
python -m unittest discover -s tests -p "test_malwarfare_map_handler.py"
python -m unittest discover -s tests -p "test_malwarfare_runtime_3840.py"
python -m unittest discover -s tests -p "test_malwarfare_3840_integration.py"
python -m unittest discover -s tests -p "test_cradle_of_death_*.py"
python -m unittest discover -s tests -p "test_minimap_red_dot_pulse.py"
python -m unittest discover -s tests -p "test_temple_variant.py"
python -m unittest discover -s tests -p "test_void_thrashing_variant.py"
python -m unittest discover -s tests -p "test_dialogue_portrait_detector.py"
python -m unittest tools.cod_countdown.test_reader
git diff --check
```

将环境变量 `SC2_TEMPLE_RECORDINGS` 指向含 12 段标注 MP4 的目录后，神庙测试还会回放不同采样步长、相位和时钟偏差下的双证据判断。

不要直接运行无筛选的 `unittest discover` 或 `pytest tests`：`tests/` 中包含依赖真实窗口、6119 API、截图样本或人工观察的调试脚本。
图像识别、DPI、全局快捷键和覆盖层位置仍需要在 Windows 与实际游戏环境中手工验证。测试时应记录分辨率、Windows 缩放、游戏语言、ROI 和识别阈值。

## 打包

仅在确实需要生成发布包时运行：

```powershell
.\build-keiframe.bat
```

脚本会先检查 PP-OCRv5 资源、地图笔记背景图和 `7z.exe`（PATH 或标准安装目录），再递归清理 `build/` 和 `dist/`，调用项目内嵌 Python 的 PyInstaller。脚本将运行时资源（包括 `resources/ocr/ppocrv5/`）复制到 `dist/` 下的发布目录，其中 `resources/memo/` 仅保留 `background.png`，其他文件和子目录均不发布。最后用 7z 最高压缩等级生成并校验同名的 `.7z` 压缩包，保留发布文件夹这一层。用户可将对应地图图片放入 `resources/memo/`。1920/2560/3840“净网行动” Runtime 均由 spec 收集；3840 Bundle 还会把 manifest 声明的纯推理 Python 文件作为可校验数据纳入 onedir 包。生成物不应提交到仓库。

## 6119 端口

无法读取游戏状态时，先确认 SC2 正在运行，并检查 `http://127.0.0.1:6119/game/` 与 `/ui/` 是否可访问。仓库中的 `端口修复.bat` 会以管理员权限调整 Windows 网络配置；仅在理解其影响且确实需要时运行。

“净网行动”标准对局继续使用 6 人槽位规则。编辑器测试局仅在玩家 ID、类型、名称与顺序完整匹配已观测的 `1,3,4,5,6` 五人签名时识别为“净网行动”，不会把任意 5 人对局一概识别为该地图。运行日志使用 `[RuntimeDiag]`、`[MapDiag]`、`[CaptureDiag]`、`[HandlerDiag]`、`[PublishDiag]` 和 `[EventDiag]` 串联限频诊断，正常流程诊断仅在 `DEBUG` 等级输出。

## 当前限制

- 依赖 Windows、SC2 窗口和固定屏幕区域；不同分辨率、语言、UI 缩放或游戏更新可能降低识别率。
- 敌方组成识别依赖随主程序发布的 PP-OCRv5 模型和字典；真实游戏中的 tooltip、识别中/失败状态替换、覆盖层位置、5 秒隐藏和 DPI 组合仍需手工验收。
- `resources/` 是运行时必需内容，源码运行和发布目录都必须保持其结构。
- 死亡摇篮中、英文倒计时支持 1920×1080、2560×1440 和 3840×2160。红底或面板不可见时读数未知，中途启用可能错过已发生的加时。
- 3840 frozen Bundle 的正式模型范围仍只有中文 `Normal` UI profile。KeiFrame 的非冻结适配层复用 2560 的六组 UI 纵向偏移，在 1920×1080 Canonical 帧上保持原 ROI 尺寸调用同一套纯推理；HSV 只筛选候选，必须由 Count Presence 唯一确认，颜色或 Profile 歧义时不发布 Count，而 Time/Paused 仍保留逐 Profile 诊断。`Normal` 已做冻结结果一致性验证；`Replay` 及其余 Profile 仅属于兼容性实验范围，真实游戏、窗口模式、DPI 与 UI 比例组合仍需手工验收。
- 1920 Count 的 c0–c4 分类已完成跨录像验证，但其 Presence 阈值沿用 2560 冻结阈值；Presence 的 Precision/FPR 仍待人工标注的 Empty 负样本验证。错误 Profile/颜色出现多候选时 Handler 保持未知而不猜测。

## 贡献

- 保持画面读取、业务状态机、提醒展示和持久化边界清晰。
- 新地图逻辑放在 `map_handlers/`，底层识别放在 `game_readers/`，不要继续把地图特例堆入主窗口。
- 不写死开发机路径；统一使用 `src.utils.fileutil` 解析运行时路径。
- 后台线程不得直接操作 Qt 控件，应通过信号、槽或主线程定时器传递结果。
- 保留历史公开名称的兼容性，避免与任务无关的大范围重命名或格式化。

## License 与致谢

项目采用 [MIT License](LICENSE)。

KeiFrame 基于 ylkangpeter 的 `sc2timer` 项目继续开发，由 Archer 维护。
