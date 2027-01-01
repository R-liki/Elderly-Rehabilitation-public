# 颐护智伴 · 疗养院智能巡护与个性化辅助服务机器人

ROS 2 Humble + Gazebo Classic 11 + Nav2 的疗养院仿真项目：TurtleBot3 Waffle 在 5 区疗养院（中间走廊 + 西北卧室 / 东北康复中心 / 西南公共娱乐区 / 东南机器人服务台）里跑通 **定点巡检 → 吃药提醒（确认 / 超时升级）→ 健康异常告警（降噪 / 确认 / 升级）** 三幕闭环，陪护人员用网页控制台（`http://localhost:5000`）查看与确认。

- **范围**：纯仿真（Gazebo Classic），底盘为 TurtleBot3 Waffle（base_only），不含机械臂。
- **边界**：机器人只做巡检、提醒与告警通知；**应急只通知、不前往**；**不做跌倒检测、不采集人脸特征**（老人只以假名化 `elder_id` 出现）。
- **不编造**：所有指标都来自本仓库脚本的实测输出，证据见 `docs/evidence/`。

> 同仓库另有一条独立的**居家版「颐护智伴」**（单机械臂 + 固定托盘、7 m×5 m 客厅+卧室、P0–P3 四航点、Next.js + PostgreSQL 后端 + ROS 2 Gazebo 仿真），代码在 [`home_care/`](home_care/README.md)，与本疗养院版并存、互不影响。

## 三幕主线

| 幕 | 触发方式 | 机器人 / 系统行为 |
|---|---|---|
| ① 定点巡检 | 控制台「开始巡检」或 `POST /api/task {"action":"start_patrol"}` | 任务管理器把 `patrol` 交给 Nav2，依次走 8 个航点（`corridor_east → rehab_door → rehab_end → bedroom_door → bedside → living → medicine_desk → home`），进度回报到控制台 |
| ② 吃药提醒 | `POST /api/med/trigger {elder_id, med_name, slot_color}` | `med_remind`（优先级 1，可抢占巡检）先到 `medicine_desk` 分药台、再到老人身边；到床边后进入 `reminding`，陪护确认 → `confirmed`；`ack_timeout_s` 内无人确认 → `escalated`（升级通知，不派机器人） |
| ③ 健康告警 | 手环模拟数据越过阈值 | 连续 3 次、持续 ≥5 s 才报 `pending_confirm`（降噪）；确认 → `acknowledged`，15 s 未确认或触及紧急阈值 → `escalated`；连续 3 次正常 → `resolved` |

任务优先级：`emergency(0) > med_remind(1) > return_home(2) > patrol(3)`；高优先级抢占，被抢占任务挂起、完成后恢复。

## 系统架构

```
                 Gazebo Classic 11 (nursing_home.world, 5 区, 9 个 Fuel 模型 + 1 个自制轮椅老人)
                     │  /scan /odom /imu /camera/image_raw /clock /tf
                     ▼
   Nav2 (AMCL + planner + controller + bt_navigator)  ◄── navigate_to_pose ──┐
                     ▲                                                        │
   ┌─────────────────┴──────────────── nursing_care 核心栈 ─────────────────┴──────────┐
   │ band_sim_node ──/nursing/band──► health_monitor_node ──/nursing/health_alert──┐    │
   │        ▲                              ▲ /nursing/health_ack                   │    │
   │        │ /nursing/sim/band_command    │                                       ▼    │
   │   dashboard_node (HTTP :5000 + 网页) ─┴─► med_reminder_node ──/nursing/med_task──► task_manager_node
   │        ▲                                    ▲ /nursing/med_ack                        │
   │        └──────── /api/state, /api/*  ◄──────┴────────── /nursing/task_state ◄────────┘
   │  vision_node（可选，人脸数量计数，不存人脸特征）→ /nursing/vision/face_count        │
   └────────────────────────────────────────────────────────────────────────────────────┘
```

- 核心逻辑全部是纯 Python、可单测的模块：`nursing_care/core/{scheduler, health, medication, patrol, vision, storage, dashboard_state, config}`；ROS 节点只做薄封装（`nursing_care/nodes/*`）。
- 模式：`nav_mode:=sim`（不依赖 Nav2 的虚拟位移，跑单测/无 Gazebo 演示）或 `nav_mode:=nav2`（真发 `NavigateToPose`，`full_demo.launch.py` 默认）。

## 仓库结构

```
Elderly-Rehabilitation/
├── README.md / CHANGELOG.md / LICENSE
├── docs/                        架构、演示脚本、实测指标、GitHub 调研、迭代记录、子代理审查、证据
├── tools/                       布局真源 + 资产生成 + 校验脚本
│   ├── layout.py                5 区布局唯一真源（墙 / 门洞 / 地板 / 柜台 / 家具 / 航点留空区）
│   ├── build_world.py           生成 worlds/nursing_home.world
│   ├── generate_map.py          导出 maps/nursing_map.pgm + .yaml（260×228, 0.05 m/px）
│   ├── check_geometry.py        航点净空 + A* 可达性 + 门宽校验
│   ├── fetch_models.py          从 Gazebo Fuel 下载 9 个官方模型（体积大，不入 git）
│   └── smoke_core_ros.py        无 Gazebo 全流程冒烟（走控制台 HTTP API，12 项检查）
└── nursing_care_ws/src/
    ├── nursing_care_interfaces/ msg: BandData / HealthAlert / MedicationTask
    ├── nursing_care/            core/ nodes/ sim/ web/ config/{elders,health_rules,waypoints}.yaml
    │                            test/ (11 个测试文件, 76 条)  launch/core_stack.launch.py
    └── nursing_care_gazebo/     worlds/ maps/ config/nav2_params.yaml
                                 models/nursing_elder_wheelchair/  launch/{gazebo_world,navigation,full_demo}.launch.py
```

## 快速开始（Ubuntu 22.04 + ROS 2 Humble）

```bash
# 1) 依赖（Humble 桌面版已带 Gazebo Classic 11）
sudo apt install ros-humble-navigation2 ros-humble-nav2-bringup ros-humble-gazebo-ros-pkgs \
     ros-humble-turtlebot3-gazebo ros-humble-turtlebot3-description ros-humble-robot-state-publisher

# 2) 下载 9 个 Fuel 家具/人物模型到 nursing_care_gazebo/models/（约 12 MB，不入 git）
/usr/bin/python3 tools/fetch_models.py

# 2b) 生成二进制地图 nursing_map.pgm（与 worlds/nursing_home.world 同源，输出确定性；仓库不存二进制文件）
/usr/bin/python3 tools/generate_map.py

# 3) 编译
source /opt/ros/humble/setup.bash
cd nursing_care_ws
colcon build --symlink-install --cmake-args -DPython3_EXECUTABLE=/usr/bin/python3
source install/setup.bash

# 4) 单元测试（76 条）
cd src/nursing_care && PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 PYTHONPATH=$PWD:$PYTHONPATH \
    /usr/bin/python3 -m pytest test -q && cd ../../..

# 5) 无 Gazebo 全流程冒烟（12 项检查，约 1 分钟）
/usr/bin/python3 tools/smoke_core_ros.py

# 6) 一键全仿真（Gazebo + Nav2 + 核心栈）；无头加 gui:=false
ros2 launch nursing_care_gazebo full_demo.launch.py
#    浏览器打开 http://localhost:5000
```

> 若机器默认 `python3` 不是 3.10（例如被 pyenv / 其它解释器覆盖），请先在 PATH 前置 `/usr/bin`（`export PATH=/usr/bin:$PATH`），否则 `rclpy` 会找不到 `_rclpy_pybind11`。

`full_demo.launch.py` 参数：`gui`(true)、`nav_mode`(nav2)、`with_vision`(false)、`http_port`(5000)、`ack_timeout_s`(15.0)。核心栈另有 `skip_failed_waypoints`(false，巡检跳过错点继续)、`med_cooldown_s`(300，防重复给药冷却)、`medbox_roi`(空=关)、`nav_timeout_s` / `nav_max_retries`。启动顺序为 Gazebo →（10 s）Nav2 →（22 s）核心养护栈，控制台约 30 s 后可访问；若机器更慢导致 Nav2 起来较晚，任务管理器会自动退避重试。
只改地图/场景：编辑 `tools/layout.py` → `python3 tools/build_world.py && python3 tools/generate_map.py && python3 tools/check_geometry.py` → 重编 `nursing_care_gazebo`。

## 已验证结果（2027-01-01，云主机 2 核 / 4 GB，无头）

| 检查 | 命令 | 结果 |
|---|---|---|
| 编译 | `colcon build`（3 个包） | 通过 |
| 单元测试 | `pytest test -q` | **76 passed**（第 5 轮 2026-12-31 复测；上一轮 52 passed） |
| 无 Gazebo 全流程 | `tools/smoke_core_ros.py` | **12 / 12**（巡检 8/8、吃药提醒→超时升级→确认、轻度告警→确认→恢复、紧急告警→确认→解除、reset） |
| 场景几何 | `tools/check_geometry.py` | 8 航点净空 0.35–1.20 m；4 个门洞（1.40 / 1.40 / 3.20 / 4.80 m）全过；巡检 + 两条送药路线总长 58.62 m（含 home 出发段） |
| Gazebo 场景 | `gazebo_world.launch.py gui:=false` | world 加载 13 个 include；`/scan /odom /imu /camera/image_raw /tf` 均有数据；AMCL 初始位姿 = home(4.6, −4.2) |
| 全链路联调 | `full_demo.launch.py gui:=false` → `start_patrol` | **8/8 航点全部由 Nav2 `NavigateToPose` 走完，任务 `ok=True`，230.5 s，0 次重试**（第 4 轮最终实测，限速 0.22 m/s；第 2 轮为 207.2 s） |

细节与证据文件见 `docs/metrics.md`、`docs/evidence/`。

## 文档索引

- `docs/architecture.md` — 节点/话题表、状态机、调度规则、Nav2 集成时序
- `docs/demo_script.md` — 三幕演示操作步骤（控制台 + curl）
- `docs/metrics.md` — 实测指标与复现方法
- `docs/github_survey.md` — GitHub 同类项目调研（2027-01-01 初查 + 2026-12-31 clone 复核）
- `docs/iterations.md` — 5 轮迭代记录（做了什么、发现什么、怎么改）
- `docs/reviews/` — 子代理独立审查报告

## 第 5 轮优化（2026-12-31）

在保持「疗养院 5 区 + 巡检 / 服药提醒 / 健康告警三套状态机」设定不变的前提下，吸收二次 GitHub 调研（8 个仓库 clone 复核）里可复用的工程手法：

- 巡检：`skip_failed_waypoints` 跳过错点继续本轮、每航点 `success/fail/skip` 统计、报告 `outcome`、`patrol_reports` 落库。
- 服药：防重复给药冷却、未送达→`failed`（事后 ack 不翻案）、依从性统计（`med_adherence`）。
- 健康：手环离线/低电量设备告警（仅护理端签收）、按老人 `health_overrides` 个体化阈值、告警历史。
- 看板：告警记录（含已解除）、依从性、设备告警横幅、巡检报告与药盒识别结果展示；按 `task_id` 精确确认/取消。
- 未引入（与原边界一致）：跌倒检测、人脸身份识别、语音识别、机械臂、LLM 陪伴、区块链。

详细变更见 `CHANGELOG.md` 的 v0.5.0 条目与 `docs/github_survey.md` 的「二次调研」一节。

## 已知限制

- 没有机械臂：本目录做的是 **疗养院 5 区 + 底盘 base_only（TurtleBot3 Waffle）**，8 个航点；另一版居家口径（单机械臂 + 固定托盘、7 m×5 m 两室、P0–P3 四航点、总高 1.0–1.25 m）不在本目录，其代码单独放在 [`home_care/`](home_care/README.md)，两版并存、尚未合流（见 `docs/iterations.md` 末尾）。
- 12-27 场景 2「医生通知 → 机器人找到行动不便老人并带路去康复中心」未实现；BLE 手环为模拟数据、无加密协议实现；药盒颜色识别已作为 `vision_node` 的可选 `medbox_roi` 分支接入（默认关闭，需按相机安装位置标定 ROI），只做颜色辅助校验、不做药名/条码识别。
- 服药提醒同一时刻只支持一位老人一条未完成提醒（单槽设计，遇忙提示 `med_busy` 而不是覆盖）；确认后 `med_cooldown_s`（默认 300 s）内同一老人不可再次提醒（`med_cooldown`），这是防重复给药的保护而非定时排程。
- 手环离线超过 `offline_escalate_s`（默认 300 s）只发"监测中断"告警（`kind=device`，仅护理端可签收），不会自动联系家属或派车。
- 网页控制台默认只绑定 `127.0.0.1:5000`，无登录鉴权，仅用于本机演示。
- 手环数据由 `band_sim_node` 模拟（不接真实 BLE 手环）；`vision_node` 只统计人脸数量，不做身份识别。
- 诊断阈值来自 `config/health_rules.yaml`，仅用于演示，不是医疗标准。
