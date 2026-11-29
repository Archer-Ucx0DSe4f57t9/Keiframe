# 死亡摇篮中文面板倒计时

从完整 SC2 客户端 BGR 图像读取右上角“殖民地摧毁倒计时”，返回整数剩余秒数或 `None`。例如正常底色的 `3:50` 返回 `230`。离线工具与游戏内提醒共用 `src/map_handlers/Cradle of Death/` 的推理和裁片代码。离线工具默认读取本目录的模型；验证新模型后，将相同文件复制到 `resources/templates/cradle_of_death/countdown_zh.npz` 随程序发布。

## 调用

从仓库根目录使用。每个对局或独立视频流各创建一个实例，重复使用已加载的模型。

```python
from tools.cod_countdown.reader import CountdownReader

reader = CountdownReader()
remaining_seconds = reader.update(client_bgr, timestamp_seconds)
```

- `client_bgr` 是原生客户端区的 H×W×3、uint8 BGR 数组。支持 1920×1080、2560×1440、3840×2160，以及本批神族录像实测的 2558×1440。采集方提供原始像素，识别器内部只读取右上面板。
- `timestamp_seconds` 为单调递增的秒数。视频用播放时间，例如本批录像用帧号除以 8。首次确认正常底色和中文标题后，前 12 秒静默。新对局或跳播后调用 `reader.reset()`。时间戳倒退也会自动重置。
- 正常底色接受 90 到 1800 秒，含两端。红底、缺失面板、无法确认的数字和不支持的帧均返回 `None`。每次返回值只描述当前帧。
- 已知开场结束的静态截图可用 `reader.read_frame(client_bgr)`。也可运行 `python -m tools.cod_countdown.reader "完整客户端截图.png"`，输出秒数或 `unknown`。单张截图缺少面板出现时间，开场保护由流式接口提供。

## 制模与录像验证

三档分别学习原生字形。识别时先检查边框颜色和中文标题，再切分数字行、匹配字形并检查整串中心位置与时间格式。模型内包含三档字形，不要求调用方传入种族。按原生像素保留的 2558×1440 神族视频使用 2560 档参数。

识别器只需加载本目录的 `countdown_zh.npz`（约 19.3 KiB，包含三档模型）。`test_panels.npz` 是单元测试使用的四张小面板样本。

重做模型或验证九段录像时，在仓库根目录运行以下命令，并确保 PATH 中有 FFmpeg 和 ffprobe。制模直接从原始 MP4 选取训练帧，只生成 `countdown_zh.npz`。录像验证逐帧读取面板，在终端输出统计。两条命令都可省略录像目录，默认使用相邻项目的 `sc2-capture-tool/recordings`。

```powershell
python -m tools.cod_countdown.build_model 'H:/github projects/sc2-capture-tool/recordings'
python -m tools.cod_countdown.verify 'H:/github projects/sc2-capture-tool/recordings'
python -m unittest tools.cod_countdown.test_reader
```

抽取器接受本批 8 fps 的 `CODtime宽度_种族_@出现@序列开始@自然倒数.mp4`。32 个编辑器秒数位于 `extract.py` 的 `SEQUENCE`。用序列开始和自然倒数两个近似时间定位每个稳定段的中部；模型只使用前 24 个值。最后 8 个值整组留出。片尾验证另按数字行像素变化定位每个秒值的切换帧，并用面板内部底色独立标记变红时刻。

| 九段编辑器录像的检查 | 结果 |
|---|---|
| 前 24 项的稳定中心帧 | 216/216 读对 |
| 后 8 项的稳定中心帧 | 正常底色 63/63 读对，红底 9/9 返回未知 |
| 后 8 项，每段中心前后各 6 帧 | 936/936 符合预期 |
| 片尾从 95 到 90 的正常底色帧 | 414/414 读对 |
| 片尾首次变红至视频结束 | 664/664 返回未知 |

9 段视频均参与前 24 项的训练，留出结果检验的是未见过的时间组合。同一稳定段的相邻帧只用于检查输出稳定性。实战、其他 HUD 布局和客户端缩放尚待独立验证。
