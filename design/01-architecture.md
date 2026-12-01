# 01. 整体系统架构设计

## 1. 参考产品技术剖析与痛点总结

通过对 `pc助手1.9.0` 的运行日志、模板资产及教程文档的综合分析，现有在售方案的典型架构如下：

- **开发技术**：C#（.NET Framework 4.8）+ 商业图色/后台插件（大漠插件）+ 虚拟键鼠驱动（Dv 键鼠）+ 轻量 AI 模型（YOLO）。
- **核心机制**：绑定游戏窗口句柄（HWND）→ 循环截屏执行多模板 OR 匹配（`查找:A.bmp|B.bmp`）与坐标识别 → 整数状态机（`currState: 0..99`）驱动键鼠操作 → 任务完成后串联“下一步任务”。

该方案在实战中验证了**纯视觉 + 状态机 + 环境标准化**路线的可行性，但也暴露出 6 个明显的工程痛点：

| 痛点 | 现有表现（来自日志与文档） | 本项目架构升级方案 |
| --- | --- | --- |
| **1. 强依赖静态 BMP 模板** | 765 张图 × 4 套系统/渲染兼容集 = 3,060 张 BMP；强要求 `1920×1080` + `100%` 缩放 | **混合感知引擎**：图标用多尺度模板匹配，文字/坐标/数字升级为 **OCR**，3D 场景物体用 **ONNX/YOLO**，资产量预计缩减 60%+ |
| **2. 扁平整数状态机难维护** | `currState: 0,1,2...98,99` 跳转逻辑隐式耦合；`自动喝酒` 等模块出现 `DivideByZeroException` 直接中断 | **声明式 FSM + 行为树节点**，显式状态枚举、统一超时/重试策略、全局异常隔离边界 |
| **3. 底层驱动强绑定** | 深度耦合特定第三方插件，Win10/11 后台多开受限、易触发安全软件误报 | **驱动抽象层（HAL）**：截屏与输入接口解耦，支持按需切换 DXGI/WGC/BitBlt 与标准输入/可插拔驱动 |
| **4. 日志刷屏且缺乏排障上下文** | 599 份日志高达 1.33GB（1877 万行），每秒刷屏 `查找:...结果:-1` | **结构化分级日志 + 变更去重 + 异常现场截图（Snapshot on Failure）** |
| **5. 计划编排与多角色管理偏弱** | 任务参数分散在各个页面，跨角色/多账号切换需反复改配置 | **Profile（角色档案）+ Plan Pipeline（计划流水线）**，支持拖拽编排、条件分支、定时窗口与一键导入导出 |
| **6. 缺乏离线回归测试** | 每次游戏更新或改代码都必须开真号实测 | **截图回放测试框架（Replay Harness）**：用保存的真实游戏截图离线验证感知与状态机转移 |

---

## 2. 系统分层架构

```mermaid
flowchart TD
    subgraph UI["表现层 (UI / Control Plane)"]
        WebUI["控制台 UI (基础配置 / 计划编排 / 实时监控 / 日志诊断)"]
        Hotkey["全局热键监听 (启动 / 暂停 / 停止 / 全部停止)"]
        Notify["通知中心 (提示音 / 桌面弹窗 / Webhook)"]
    end

    subgraph Orchestration["调度与守卫层 (Orchestration & Safety)"]
        ProfileMgr["多角色档案管理 (Profile Manager)"]
        Scheduler["计划编排引擎 (Plan Pipeline Scheduler)"]
        Watchdog["全局守卫 (弹窗关闭 / 死亡疗伤 / 历练丹 / 卡死检测)"]
    end

    subgraph Engine["任务执行引擎 (Task Execution Engine)"]
        FSM["有限状态机 / 行为树执行器 (FSM Runner)"]
        Nav["通用导航模块 (小地图坐标 / NPC 搜索 / 寻路状态监测)"]
        Combat["通用战斗模块 (技能循环 / 血量检测 / 脱战打坐)"]
        Tasks["业务任务插件 (初始环境 / 团练 / 授业 / 拉镖 / 种地 / 棋士 / 摆摊...)"]
    end

    subgraph Perception["视觉感知层 (Perception Layer)"]
        Matcher["多尺度模板匹配 (OpenCV)"]
        OCR["轻量文字与数字识别 (RapidOCR / PaddleOCR)"]
        Detector["目标检测 (ONNX Runtime / YOLO)"]
        Cache["帧缓存与 ROI 裁剪管理器"]
    end

    subgraph HAL["系统抽象层 (Capture & Input HAL)"]
        WinMgr["窗口管理 (HWND 枚举 / 客户区坐标 / 分辨率校验)"]
        Capture["截屏后端 (WGC / DXGI / BitBlt)"]
        Input["输入后端 (SendInput / 剪贴板粘贴 / 可插拔驱动)"]
    end

    UI --> Orchestration
    Orchestration --> Engine
    Tasks --> FSM
    Tasks --> Nav
    Tasks --> Combat
    Engine --> Perception
    Perception --> Cache
    Cache --> Capture
    Engine --> Input
    Capture --> WinMgr
    Input --> WinMgr
```

---

## 3. 核心模块职责定义

### 3.1 系统抽象层（HAL）
- **WindowManager**：负责窗口枚举、绑定、焦点状态检查、客户区分辨率校验（如非 `1920×1080` 时自动计算缩放比或给出明确引导）。
- **CaptureBackend（接口）**：统一输出 `BGR` / `BGRA` 帧缓冲，默认按需按帧率上限（如 10~20 FPS）抓取并缓存，同一 Tick 内多次识别共享同一帧，避免重复截屏开销。
  - 前台高性能推荐：`Windows Graphics Capture (WGC)` 或 `DXGI Desktop Duplication`。
  - 窗口级/兼容模式：`PrintWindow` / `BitBlt`。
- **InputBackend（接口）**：抽象点击、移动、拖拽、组合键、长按（如 `移动按键:w,200毫秒`）、中文文本输入（剪贴板安全写入 + `Ctrl+V`，用于地图查找 NPC）。内置拟人化微小抖动（坐标 ±2px、间隔随机抖动）。

### 3.2 视觉感知层（Perception）
- **FrameContext**：封装单次 Tick 的截图与 ROI（Region of Interest）裁剪，所有识别都在限定 ROI 内执行，降低误识别率与 CPU 占用。
- **三路融合识别**：
  1. `find_template(group, names, roi, threshold)`：支持多模板 OR 匹配（保留参考软件的优秀实践），返回命中索引、置信度与中心坐标。
  2. `read_text(roi)` / `read_coords(minimap_roi)`：直接读取小地图坐标 `(x, y)`、倒计时、角色血蓝/体力值、弹窗文字。
  3. `detect_objects(model, roi)`：ONNX Runtime 加载轻量 YOLO 模型（如种地作物定位、打猎目标、QTE 方向键/音符识别）。

### 3.3 通用能力层（Shared Primitives）
从 24 份实测日志中可以抽取出 5 个跨任务高度复用的原子能力，**严禁在各任务中重复编写**：
1. **UI 清理器（UI Cleaner）**：循环识别并关闭右上角红叉、确认/取消弹窗、NPC 退出按钮，将界面复位到“干净主画面”。
2. **导航器（Navigator）**：
   - 场景识别（通过小地图或 T 点识别五大主城/门派场景）；
   - NPC 寻路（打开地图 → 查找 NPC → 剪贴板粘贴输入 → 点击查找图标）；
   - 坐标寻路（输入 `X, Y` 坐标并触发自动寻路）；
   - **移动与卡死检测**：定时采样小地图坐标，连续 N 秒坐标变化小于阈值时触发脱困动作（如短按 `W/S/A/D`、跳跃或重新发起寻路）。
3. **坐骑与位移管理器**：移动前自动检测御风/马哨/普通马快捷栏状态，上马加速。
4. **通用战斗循环**：依据“日常设置”中配置的 1~6 号输出技能栏轮询施法，检测 `进入战斗 / 离开战斗 / 目标已死亡` 状态，战后按需自动打坐回血。
5. **QTE / 节奏按键引擎**：供团练、授业、自动按 `↑↓←→JK` 键、弹琴共享的低延迟高频识别与按键循环（独立高帧率通道，30~60 FPS）。

### 3.4 调度与守卫层（Scheduler & Watchdog）
- **Plan Pipeline（计划流水线）**：按用户编排的顺序/时间窗口依次调度任务，支持单任务独立运行与多任务串联运行。
- **Global Watchdog（全局守卫）**：以中间件/Hook 形式挂载在状态机每个 Tick 前后：
  - **弹窗清理守卫**：检测并关闭系统横幅/活动提示等遮挡弹窗（对应日志中的 `全局-关闭提示`）；
  - **死亡守卫**：检测死亡弹窗 → 自动就近疗伤 → 累加死亡计数 → 达到上限（如 10 次）自动停止任务并告警；
  - **状态维护守卫**：挂机/日常期间定时检查历练状态、体力值，自动使用历练丹/体力食物；
  - **安全/防卡死守卫**：单个状态停留超过阈值自动重置或回退到安全状态；触发奇遇/验证/异常时播放提示音并弹窗通知用户人工介入。

---

## 4. 技术栈选型推荐

综合开发效率、视觉生态（OpenCV / ONNX / OCR）与界面体验，推荐以下两种主力技术栈：

### 方案 A（推荐）：Python 后端引擎 + Web/桌面混合控制台
- **核心引擎**：`Python 3.11+` + `OpenCV` + `onnxruntime` + `RapidOCR` + `pywin32` / `windows-capture`
- **配置与校验**：`Pydantic v2` + `YAML/JSON`
- **UI 界面**：
  - 轻量桌面方案：`PySide6`（原生窗口、系统托盘、全局热键体验极佳）
  - 现代 Web 方案：`FastAPI + Vue 3 (Element Plus / Naive UI)`，可打包为 `pywebview` 桌面窗口，界面风格可直接对标 `ookan.com/jy` 的现代化后台布局
- **优势**：AI/CV 生态无敌、脚本状态机开发迭代极快、易于写离线截图单测。

### 方案 B：C# (.NET 8) + WPF / Avalonia + OpenCvSharp + OnnxRuntime
- **优势**：单文件原生发布体积小、Windows API 互操作直接、与参考软件同源生态。
- **劣势**：CV/OCR 调试与快速原型效率略低于 Python。

> **建议**：初期优先采用 **方案 A（Python 核心引擎 + FastAPI/Vue3 或 PySide6 控制台）**，1~2 周即可跑通 MVP（初始环境 + 计划编排 + 团练/授业/拉镖），后续如对分发体积有要求可用 Nuitka 打包。
