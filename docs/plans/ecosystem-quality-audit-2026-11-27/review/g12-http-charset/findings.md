# G12 HTTP 字符集调查

HTTP 客户端将响应 MIME 截断到分号后的参数之前，正常保留实体字节却把解码证据丢掉。独立回归证明同一 SHA/大小/MIME 下，GB 编码且没有正文编码声明的业务句无法从公开 processed-document 正确读出。

有界 HTTP 完成后持续保存最后响应供识别的 charset codec，不存任意响应头。留存捕获在入库失败后保留它，canonical 原件旁车作为现有不可变来源记录保存它。描述层按同 SHA/大小/基础 MIME 和官方捕获属性取值，任何其他调用者或旧记录没有值时继续原来的字节解码。公开处理器收到的是 pathless 描述，归属、下载授权和源版本结构没有新增门禁。

摘要 AUTO 的生产接线还需要单独收口：

1. automation/narrative_batch_preparation 从公开 SourceProcessingDescriptor 取得已冻结的 HTML parser 输入。在备选语言探测中使用同一输入。模拟 reader 保留可选兼容。
2. automation/narrative_batch 的新作业把正规 codec 放入已有 normalization_identity/parser_components。现有 generation_manifest 已纳入 causal hash，别额外重写 SourceRef、加全局版本或独立缓存。没有实际 codec 的早期作业继续相同 cache key。
3. narrative_select 和 narrative_material_replay 都从同一作业已冻结的 parser_components 恢复码表。已经有摘要的旧 generation 保留上一次解析行为，不能只读取新的当前元数据后校验旧 span；按读界面接线而不是让 AUTO 自己打开旁车。
4. 用实际 HTTP 编码原件跑定向选择、假模型摘要、冷缓存复用、暂停继续、相同字节但规范 codec 不同不撞键。分别核对旧作业哈希仍可读、零重复模型调用和下载，且正文定位器仍可回放。
