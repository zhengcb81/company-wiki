# G12 HTTP 字符集调查

HTTP 客户端原来从捕获中丢掉 Content-Type 的 charset 参数。原始字节、SHA、大小和基础 MIME 始终正确，但没有正文编码声明的 GB HTML 会在 processed-document 读成乱码。AUTO 没有使用已经持久化的传输观察，在实际原文没有语言标记时报告 SOURCE_LANGUAGE_TEXT_INVALID，模型尚未执行。

A 在最后一个实际响应完成后存已识别的 codec。保留捕获失败可沿原 ID 恢复，正式原件用既有的 canonical provenance 记录这一观察。描述层按同版本 SHA、大小、基础 MIME 和官方生产者核对，不让任意 HTTP 头、调用者传入的捕获收据或来源文件路径跨层。无可用提示时回到原先解码顺序，BOM 优先。

B 通过公开的 SourceProcessingDescriptor 将可用的 codec 冻结进已有 source_metadata。语言采样、共享 HTML 段落解析、验证和冷读回放都使用原件相同的解码配方。真正有该字段的源才在 parser_components 绑定 codec，过去没有 codec 的研判缓存与其 wire 结构不变化。旧的完整任务继续按冻结配方回放，不从今天的原件元数据改写旧产物。不存在的可选原件描述保持原有解码，真实来源状态或字节变化继续由原件 owner 拒绝。

不同 codec 能从同一原件产生不同释义，原始内容的 SHA 不足以识别摘要缓存。现有生成散列包含源元数据和 parser 配方，测试用同组原件及同样的源标识把 GB18030 与 CP1252 分开，真实 artifact index 不能把后一组误当作前一组。

旧 HTML 电话会逐行读取用 UTF-8重建字节偏移。这里只扩展原本使用通用 HTML 段落规范化的文档，旧电话会的 TXT 和其他读取方式保留各自行为。
