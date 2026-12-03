# CWP-G12 HTTP HTML 字符集

基线 cf6a0bcca，工区 C:/Temp/s6a/cwg16，分支 codex/s6-cwp-http-charset。本次负责有界 HTTP 捕获、原件所有者和 processed-document 公开读取。

1. 用实际 capture、不可变入库和新目录对象复现只有 Content-Type 声明的中文正文解码失败。
2. 仅成功响应产生正规化的文本 codec 值；通过已有留存捕获和 canonical provenance 传递。在描述精确 SourceRef 时由原件 owner 投影，processed-document 不访问旁车/目录。
3. 用独立夹具验证 HTML 字符集、BOM 优先、未知/缺省提示、本地导入元数据隔离、失败留存恢复和原文无新下载复用。原件字节、哈希、MIME、期次不改。
4. 总控独审并线。AUTO 摘要的 parser components 与旧生成回放另列后续，具体见 findings。

## 下一步

将当前读取切片随 B0 主线顺序交总控独审，按实际发布状态记账。在摘要闭环收口时通过现有批处理 recipe 绑定扩展。
