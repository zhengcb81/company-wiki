# CWP-G14 进度

## 2026-12-03

- 对照根门禁台账、源码和正常入口。将 provider 下载隔离与 canonical publication 两层问题分开。确认 scanner 在文件准备前就开 SQLite 写事务。
- 基线独立 Windows 无窗试验完成。A copy 屏障、B local reconcile 和公开 ensure、Gamma 单独写、Delta 只读和独立 SQLite 写均留证。A scanner 屏障复现第二层写锁。独立目录自动清除。
- 首次探针错误将 `SourceCatalog` 当作 context manager。已改成显式 close。增强探针首次从 ensure 顶层读 reason，已改成实际 `acquisition.reason`。两次均为探针错误，修正后基线断言通过。
- A 阶段只读结束后另开独立事务工作区 `C:/Temp/s6a/cwg14`，基线 `761d7bd48`。G08 与 writer 来源路径的合流由总控决定。
- B1 的原生 SQLite 回归完成。旧版五项预期失败、两项原子可见性与回滚控制通过。候选八项新回归通过，涵盖多批提交和真实缺件；首轮 152 项受影响测试通过。隔离目录均已恢复为空。候选等待总控独审。完整 G14 未并线、部署或正式验收。
- 总控源码独审提出 SQLite 等锁期间原件变化。独立第二 writer 试验基线 1 项 RED；改成取得真实写锁后的单次文件身份复核，候选 9 项专项通过，继续由总控核对冻结版。
