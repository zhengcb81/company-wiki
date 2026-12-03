# G12 HTTP 字符集进度

- RED：真实 bounded capture 后用公开 processed-document 冷读，GB 编码正文未正确显示。MIME 和完整原文字节原先都正确。
- 实现原件 owner 的可选 codec 捕获与投影，使用现有规范化解码器。冷读四个对照通过。
- 测试只使用 httpx MockTransport、原先已有的本地 socket 对和独立原件工作区。无供应商访问，无真实数据写入。
- 本地集成和公开抽象层 63 项、HTML 与扫描边界 31 项、最终针对性端到端 6 项均通过。故障留存基于原作业恢复，保持原件与零下载。
