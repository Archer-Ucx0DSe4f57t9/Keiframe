# 净网行动：停用的中文 OCR

此目录按原仓库相对路径保存历史资料，不由 KeiFrame 导入、校验或打包。

- `src/config.py`：从运行时配置移出的旧中文模板预处理参数，仅保留 `OCR_CONFIG['zh']`。原配置的中文 ROI 仍留在生产路径，供设置界面和旧配置兼容使用。
- `resources/templates/malwarfare/zh_{blue,green,orange,yellow}/`：旧中文模板。英文模板和共用模板匹配代码仍在原路径，为英文 legacy Handler 服务。
- `src/map_handlers/malwarfare/runtime/time_3840.py` 和 `resources/templates/malwarfare/runtime_3840/time/model.npz`：被 Candidate-v5 替代的 3840 Time Candidate-v4 源码和权重。旧源码保留原相对导入，用于在原包结构中对照或恢复，不是独立运行时。
