# 03. 核心功能模块与状态机蓝图

基于 `docs/pc助手1.9.0/log/` 的 24 个实测高频场景统计（按使用频次与时长排序）以及 `data/` 中 60 组模板资产，整理出完整的功能版图、分阶段路线图及核心场景的状态机设计。

---

## 1. 功能全景矩阵与分阶段路线图（Roadmap）

根据你的历史使用日志（599 份日志中，**自动按 QTE 键 115 次、拉镖 113 次、挂机 90 次、授业 63 次、团练 61 次、在线摆摊 49 次、剧情任务 24 次** 占绝对主力），建议按 **P0 → P1 → P2** 三阶段迭代交付：

| 阶段 | 优先级定位 | 包含模块 |
| --- | --- | --- |
| **Phase 1 (MVP)** | 高频核心日常 + 底座 | 窗口绑定、**初始环境自检**、全局设置与守卫、**计划编排器（jiHua）**、**团练**、**授业**、**拉镖**、**挂机（自动历练丹）**、**自动按 `↑↓←→JK` 键** |
| **Phase 2 (高频扩展)** | 挂机收益 + 生活 + 工具 | **在线摆摊**、**种地（普通+定点 YOLO）**、**棋士**、**剧情任务**、**挑战师傅**、**刺探**、**自动喝酒**、键盘连按、鼠标连点、清理门禁奖励 |
| **Phase 3 (全量覆盖)** | 专项活动与门派日常 | 踢馆、江湖豪杰、凌霄城、门禁、心魔、红尘、漠西/金乌岛/碧落/黄泉、生活技能（弹琴/钓鱼/打猎/采集/养蚕/合成/山庄种地）、各大门派日常（华山/五仙/血刀/念萝/星渺/达摩/神水/神机/天涯/长风） |

---

## 2. 核心场景状态机（FSM）详细设计

为避免参考软件中 `currState: 0, 1, 2...98, 99` 难以阅读和维护的问题，本项目所有任务统一使用**具名状态枚举 + 超时保护 + 统一退出码（`COMPLETED` / `EXHAUSTED` / `FAILED`）**。

### 2.1 初始环境自检（`env_init`）
> 参考实测日志：`初始环境-合并日志.txt`（原 `S0~S16 -> S97`）

```mermaid
stateDiagram-v2
    [*] --> CHECK_WINDOW: 校验窗口分辨率与缩放
    CHECK_WINDOW --> CHECK_ANCHORS: 识别头像 / 小地图 / 坐标 / 任务栏
    CHECK_ANCHORS --> CHECK_HOTKEYS: 依次测试 B(背包) N(江湖助力) T(回城) J(门派)
    CHECK_HOTKEYS --> OPEN_SETTINGS: ESC 打开个性设置
    OPEN_SETTINGS --> CONFIG_CAMERA: 镜头与角色朝向 + 自动拾取
    CONFIG_CAMERA --> CONFIG_HEAD_INFO: 头顶信息恢复默认
    CONFIG_HEAD_INFO --> CONFIG_COMBAT: 战斗高级(勾选目标过远/自动选择, 取消非战斗招架)
    CONFIG_COMBAT --> CONFIG_SOCIAL: 社交(关闭横幅提示)
    CONFIG_SOCIAL --> CONFIG_OTHER: 其他(缩放1.0/动态模糊/取消寻路上马)
    CONFIG_OTHER --> CONFIG_VIDEO_UI: 视频(关闭广角) + 小界面(关闭遮挡面板)
    CONFIG_VIDEO_UI --> CLEANUP: 关闭所有设置弹窗
    CLEANUP --> [*]: COMPLETED
```

- **设计改进**：每步失败时返回结构化错误码（如 `ERR_MINIMAP_MISSING`、`ERR_SCALE_NOT_100`），UI 直接展示对应修复步骤，避免盲目重试。

---

### 2.2 团练与授业（`tuanlian` / `shouye`）
> 参考实测日志：`团练-合并日志.txt`、`授业-合并日志.txt`、`自动按↑↓←→JK键-合并日志.txt`

**核心参数**：
- 团练：`solo_mode`（单人/多人）、`target_count`（目标次数，默认 4）
- 授业：`scene`（当前场景）、`target_count`（目标次数，默认 8）

```mermaid
stateDiagram-v2
    [*] --> INIT: 清理弹窗 & 判断模式
    INIT --> JOIN_SOLO: 单人团练
    INIT --> WAIT_PARTY: 多人团练(聊天申请/检测点击加入)
    INIT --> NAV_MASTER: 授业(寻路授业高人 & 校验时段)
    JOIN_SOLO --> QTE_LOOP: 检测到团练/授业状态图标
    WAIT_PARTY --> QTE_LOOP: 成功加入
    NAV_MASTER --> WAIT_SLOT: 不在授业时段 -> 等待重试
    WAIT_SLOT --> NAV_MASTER
    NAV_MASTER --> QTE_LOOP: 成功加入授业
    QTE_LOOP --> CHECK_COUNT: 本轮结束
    CHECK_COUNT --> INIT: 未达目标次数
    CHECK_COUNT --> [*]: 达到次数 (COMPLETED)
```

- **高频 QTE 引擎要点**：
  - 进入 `QTE_LOOP` 后切换至高帧率采样（30~60 FPS），仅裁剪屏幕下方 QTE 按键条 ROI 区域；
  - 识别序列如 `←↑J`、`→→←→J` 后按序输出按键，每键间隔 40~80ms（带轻微随机抖动）；
  - 独立暴露为**小工具任务（`auto_qte`）**，供玩家手动进团练/授业时单独开启。

---

### 2.3 拉镖（`labiao`）
> 参考实测日志：`拉镖-合并日志.txt`（原 `S0~S7`）

**核心参数**：`target_count`（次数）、`invite_players`（打完 BOSS 邀请名单）、`convert_to_raid`（队伍转团队）、`auto_shout`（打完自动喊话）、`keep_party`（队伍不解散）。

```mermaid
stateDiagram-v2
    [*] --> DETECT_SCENE: 识别五大主城(苏州/成都/燕京/洛阳/金陵)
    DETECT_SCENE --> SETUP_PARTY: 按需解散并建队 / 转团队
    SETUP_PARTY --> NAV_TO_NPC: 寻路对应主城镖头 NPC & 上马
    NAV_TO_NPC --> ACCEPT_ESCORT: 对话接镖(失败则重置)
    ACCEPT_ESCORT --> ESCORT_FOLLOW: 护送移动(持续监控小地图坐标与旗子图标)
    ESCORT_FOLLOW --> COMBAT_BOSS: 检测到进入战斗/BOSS血条
    COMBAT_BOSS --> POST_BOSS: 离开战斗 -> 自动打坐回血
    POST_BOSS --> INVITE_AND_SHOUT: 按需邀请指定玩家 / 当前频道喊话
    INVITE_AND_SHOUT --> DELIVER_ESCORT: 交镖完成, 计数 +1
    DELIVER_ESCORT --> SETUP_PARTY: 未达目标次数
    DELIVER_ESCORT --> [*]: 达到次数 (COMPLETED)
```

- **关键防呆**：右上角“旗子”图标不可被遮挡；每次接镖前检测人物状态与背包/安全保护设置。

---

### 2.4 种地（`farming`，含普通模式与定点模式）
> 参考实测日志：`种地-合并日志.txt`（原 `S0~S7, S21`）及网页教程

**核心参数**：`fertilize_times`（施肥次数）、`target_count`（种植次数）、`fixed_point_mode`（定点种地开关）、`crop_screen_pos`（定点扫描优先坐标）、`seed_filter`（种子筛选）。

- **状态流转**：
  1. `INIT`：记录起始小地图坐标（如 `495, 759`），打开背包检查种子与肥料；
  2. `PLANT`：按左上到右下顺序识别种子图标并点击种植；
  3. `LOCATE_CROP`：
     - **定点模式**：优先扫描用户配置的 `crop_screen_pos`；
     - **普通模式**：调用 `YOLO` 检测农田中的作物，未找到时短按移动或返回起始坐标；
  4. `FERTILIZE_AND_HARVEST`：连续施肥至成熟后拾取，计数 +1；
  5. **差异化退出策略**：
     - 达到次数或识别到 `体力不足` → 返回 `EXHAUSTED`（**允许计划引擎继续执行下一步任务**）；
     - 识别到 `种子不足 / 肥料不足 / 背包已满` → 返回 `FAILED`（**停止计划并告警**）。

---

### 2.5 棋士（`qishi`）
> 参考实测日志：`棋士-合并日志.txt`（原 `S0~S4`）

- **状态流转**：自动识别当前城市 → 遍历用户勾选的对弈 NPC 列表 → 地图粘贴查找 NPC 并寻路 → 对话进入棋局 → 匹配已收录棋谱（原 46 组棋谱规则库，建议抽象为 JSON 棋谱坐标表）→ 自动落子；若遇未收录棋谱则记录日志并跳过前往下一个 NPC。

---

### 2.6 挂机与在线摆摊（`idle_hang` / `stall`）
> 参考实测日志：`挂机-合并日志.txt`、`在线摆摊-合并日志.txt`

- **挂机**：常驻监控 `历练状态` 图标，状态消失时自动打开背包使用 `历练丹`（如日志中每约 60 分钟自动补吃一次），并配合全局守卫清理弹窗。
- **在线摆摊**：记录起始摆摊坐标（如 `479, 372`）→ 开启摆摊 → 周期性巡检是否被挤开/中断 → 若偏离坐标则自动地图寻路回位并重新摆摊。

---

### 2.7 异常教训修正清单（来自真实日志）
1. **`自动喝酒` 除零崩溃**：原日志中当用户将部分间隔参数留空（`""`）时触发 `System.DivideByZeroException` → 本项目所有任务参数均由 `Pydantic` 强校验（设定合理默认值与最小值 `>= 1`），杜绝运行时除零与空指针异常。
2. **弹窗死循环**：原日志中出现过连续 10 秒刷屏 `全局-关闭提示` → 全局守卫增加**连续触发熔断机制**（如 10 秒内连续触发 5 次同类型弹窗关闭仍未消失，则自动截图并暂停告警）。
