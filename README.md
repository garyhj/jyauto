# jyauto — 九阴真经视觉自动化辅助软件设计方案

本项目旨在设计并实现一套**模块化、可维护、纯视觉驱动（Vision-based RPA）**的《九阴真经》桌面自动化辅助框架。

本方案综合参考了 [docs/](docs/) 中的三类一手资料：
1. **在售软件运行日志**（[docs/pc助手1.9.0/log/_索引.md](docs/pc助手1.9.0/log/_索引.md)）：覆盖 24 个高频场景、599 份原始日志，提炼出真实任务状态机、参数结构、异常重试与全局守卫机制。
2. **模板资产分类结构**（`docs/pc助手1.9.0/data/`）：覆盖 60 个功能分组、765 项视觉特征点（含 4 套系统/渲染兼容集），用于规划原创的视觉感知与资产分层体系。
3. **产品操作文档与交互逻辑**（`docs/网页教程/`）：参考其“新手引导 → 初始环境自检 → 基础配置 / 任务计划编排（`jiChu/jiHua`）→ 专项日常/生活/工具”的产品路径。

---

## 设计文档导航

| 文档 | 内容摘要 |
| --- | --- |
| [01-architecture.md](design/01-architecture.md) | 整体分层架构、技术栈选型、核心引擎（感知/决策/执行/调度/守卫）及相比传统脚本的 6 大升级 |
| [02-ui-and-plan-system.md](design/02-ui-and-plan-system.md) | 界面信息架构、“基础/计划”任务编排系统交互逻辑、配置 Schema 与多角色 Profile 设计 |
| [03-modules-and-fsm.md](design/03-modules-and-fsm.md) | 全量功能矩阵、MVP 分阶段路线图，以及核心场景（初始环境、团练、授业、拉镖、种地、摆摊等）状态机蓝图 |
| [04-assets-and-perception.md](design/04-assets-and-perception.md) | 视觉感知策略（模板匹配 + OCR + ONNX/YOLO 混合方案）、原创资产目录规范与抗分辨率/字体漂移设计 |

---

## 推荐项目代码结构（后续开发落地参考）

```text
jyauto/
├── design/                     # 架构与产品设计文档（当前阶段产出）
├── docs/                       # 外部参考资料（建议后续通过 .gitignore 排除大体积二进制与日志）
├── src/
│   ├── core/                   # 核心引擎
│   │   ├── capture/            # 截屏后端抽象（DXGI / WGC / BitBlt）
│   │   ├── input/              # 键鼠输入后端抽象（SendInput / 窗口消息 / 可插拔驱动）
│   │   ├── vision/             # 视觉感知（OpenCV 模板匹配、RapidOCR、ONNX/YOLO 推理）
│   │   ├── fsm/                # 状态机 / 行为树基类、超时与卡死检测、异常边界
│   │   ├── navigation/         # 通用导航能力（小地图坐标识别、NPC 查找、寻路卡死恢复）
│   │   ├── scheduler/          # 计划编排引擎（Plan Pipeline、条件流转、定时触发）
│   │   └── watchdog/           # 全局守卫（弹窗关闭、死亡疗伤、历练丹/体力维护、断线告警）
│   ├── tasks/                  # 业务任务插件（每个任务独立目录：schema + fsm + tests）
│   │   ├── env_init/           # 初始环境自检与标准化
│   │   ├── tuanlian/           # 团练 + 方向键/JKL QTE
│   │   ├── shouye/             # 授业
│   │   ├── labiao/             # 拉镖
│   │   ├── farming/            # 种地 / 定点种地
│   │   ├── qishi/              # 棋士
│   │   ├── stall/              # 在线摆摊 / 挂机
│   │   └── tools/              # 连点、连按、自动按 QTE 键、自动喝酒等小工具
│   ├── ui/                     # 桌面/Web 控制台（任务计划编排、实时日志、状态监控）
│   └── config/                 # 配置加载与 Pydantic 校验（多角色 Profile、技能栏、全局设置）
├── assets/                     # 原创视觉资产（按功能分组 + ROI 元数据 JSON + ONNX 模型）
└── tests/                      # 离线截图回放测试（基于真实游戏截图验证识别与状态流转）
```

---

## 仓库维护建议

- `docs/` 中包含体积较大的原始日志（数百 MB）及第三方可执行文件；若仓库对外公开，建议仅保留脱敏后的设计文档与结构化配置，将第三方二进制与原始大日志移出 Git 跟踪并加入 `.gitignore`。
