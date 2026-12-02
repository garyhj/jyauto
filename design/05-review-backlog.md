# 05. 架构评审与后续演进清单（Review Backlog）

记录外部代码评审提出的核心改进项及落地状态，作为 Phase 1 后续迭代路线图：

## 已在 `v0.1.5` 落地（P0）
- [x] **骨架任务诚实报错**：新增 `TaskStatus.NOT_IMPLEMENTED`，`tuanlian / shouye / labiao / idle_hang` 骨架不再谎报 `COMPLETED`；默认计划禁用未实现骨架。
- [x] **前台截屏复用 `mss`**：`ForegroundCaptureBackend` 改为 `threading.local()` 复用实例，消除 20 FPS 下的高频创建销毁。
- [x] **Watchdog 降频与死亡等待**：弹窗全屏检测降频至每 `0.5s` 一次；`record_death` 实际执行可中断等待 `death_wait_seconds`。
- [x] **`LOOP` 上限与总时长保护**：`PlanRunner` 增加 `max_loops` 上限，`BaseTask` 增加 `max_duration_sec` 总超时防护。
- [x] **失败现场快照**：`BaseTask` 在 `FAILED` 或未捕获异常时自动写入 `snapshots/failure_*.png` + `.json`。
- [x] **1080p 精确边界 + 文档热键同步**：`is_standard_1080p` 修正为 `1900..1940 × 1040..1100`；设计文档热键统一为 `F6/F7/F8`。
- [x] **OpenCV 合成图单测**：新增 `tests/test_vision_cv.py`，在 Windows CI 实测四角掩码、多实例 NMS 与阈值边界。

## 下一阶段架构升级（P1，QTE 真机跑通后推进）
- [ ] **共享原子能力层**：在写团练/授业/拉镖前，先抽离 `UICleaner`（清屏/关弹窗）、`Navigator`（小地图 OCR 坐标 + NPC 查找 + 卡死脱困）、`CombatLoop`（通用技能循环）。
- [ ] **`FrameContext` + `WorldState` 黑板**：单 tick 封装帧与 ROI 裁剪缓存，守卫与业务任务共享结构化世界状态（当前场景、坐标、血量、战斗态）。
- [ ] **任务参数 Pydantic 模型化**：每个业务任务绑定独立 Params Model，注册表创建时强校验，支持 UI 表单自动驱动。
- [ ] **多尺度模板匹配**：按窗口相对 1080p 的缩放比动态缩放模板或小金字塔匹配，适配 2K/4K 窗口。
- [ ] **后台模式自检**：在 `EnvInitTask` 增加后台截屏非黑检测与无害试探按键验证，不支持时明确提示切前台。
- [ ] **仓库瘦身与洁净室整理**：若仓库长期公开，将 `docs/` 中的大体积第三方二进制与合并日志迁出或转为私有备份。
