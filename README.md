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

- `task_manager_node`：唯一向 Nav2 发目标点的节点；`patrol` / `med_remind` / `return_home` 排队与抢占；到位门限 0.35 m / 0.3 rad，单点超时 90 s，`patrol` 失败 3 次/100 s 级联中止并 `return_home`。
- `med_reminder_node`：吃药任务（`medicine_desk` 取药点 → 老人所在房间）；到床边后 `reminding`，`ack_timeout_s`（默认 15 s）无人确认 → `escalated`。
- `health_monitor_node`：手环连续 3 次越阈且持续 ≥5 s 才 `pending_confirm`（降噪）；`emergency` 阈值（SpO₂<90、HR<48 或 >130）直接 `escalated`；15 s 未确认自动升级；同一老人同类 60 s 冷却。
- `dashboard_node`：HTTP :5000 + 网页，`POST /api/med/ack` 完成后返回 `to_point` 指挥机器人回位。
- 全部节点纯 Python（`rclpy` + `fastapi`/`uvicorn`），无机械臂、无 BLE 硬件；手环、语音、人脸数量均为模拟/可选。

## 一、我做到哪一步

| 交付项 | 状态 |
|---|---|
| 户型 / 地图 / 航点 / 布局校验 | 已交付（`check_home_geometry.py`、`export_layout.py --check` 均通过） |
| ROS 2 节点与三幕逻辑（纯 Python） | 已交付（5 个节点 + 10 个测试模块） |
| 网页控制台 | 已交付（控制台 + 状态卡 + 确认按钮 + 导出） |
| 单元 / 集成 / 随机压力测试 | 已交付（`pytest`、`test_*.py` 实测通过，见 `docs/evidence/test-output.txt`） |
| Gazebo 实机仿真（`nursing_home.world`） | 已交付（`nursing_care_gazebo` 包：world + 机器人 spawn + Nav2 参数） |
| ROS 2 打包与可启动性 | 已交付（`ros2 pkg` 可构建；`tests/test_ros_packaging.py` 在缺 ROS 环境时会 skip；**未在真 ROS 2 环境里 launch 验证**） |
| 独立评测脚本（记录式指标） | 已交付（`eval_metrics.py` 只从实际记录计算，不编造；证据见 `docs/evidence/`） |

> 说明：ROS 2 运行时（Gazebo/Nav2）在本机写代码的容器里不可用，故 ROS 2 的 launch 实跑、AMCL 收敛、Nav2 真实到达时间属于**未验证**项；本文不给出未经实测的指标数字，只声明已验证范围内的结果。

## 二、怎么跑

### 1. 只跑纯逻辑部分（无 ROS 2，任意 Linux / 容器）

```bash
cd nursing_care
python3 -m pip install --target ./.vendor -r ros2_ws/src/nursing_care/requirements-dev.txt
PYTHONPATH=./.vendor:./ros2_ws/src/nursing_care python3 -m pytest ros2_ws/src/nursing_care/tests -q
```

### 2. 在自备 Ubuntu 22.04 + ROS 2 Humble 上运行

```bash
bash tools/setup_ros_env.sh           # 只装到当前 $HOME/ros2_env，不碰系统包
source ~/ros2_env/install/local_setup.bash
cd ros2_ws && colcon build --symlink-install
source install/setup.bash
ros2 launch nursing_care_gazebo full_demo.launch.py
```

或本地直接用 `nursing_care/sim_gateway.py`（不依赖 Gazebo，纯内存仿真，跑完整三幕）：

```bash
cd nursing_care
PYTHONPATH=./.vendor:./ros2_ws/src/nursing_care python3 -m nursing_care.sim_gateway
```

### 3. 评测 / 证据

```bash
cd nursing_care
PYTHONPATH=./.vendor:./ros2_ws/src/nursing_care python3 -m nursing_care.eval_metrics --help
```

## 仓库结构

```text
README.md                       本文件：交付总览（一、二、三幕、架构）
nursing_care/
  docs/                         交付说明、证据与过程记录
  ros2_ws/src/nursing_care/     核心节点包（task_manager / med_reminder / health_monitor / band_sim / dashboard / vision / sim_gateway）
  ros2_ws/src/nursing_care_gazebo/  Gazebo world + 机器人 + Nav2 参数
  ros2_ws/src/nursing_care_interfaces/  自定义消息/服务
  tests/                        单元/集成/随机压力测试
  tools/                        地图/航点生成、几何校验、评测脚本
  config/                       健康规则阈值、演示脚本
  eval/                         评测记录
  docs/evidence/                实测证据
```

## 三、核心边界与参数

- **边界**：机器人只做巡检、提醒与告警通知；**应急只通知、不前往**；**不做跌倒检测、不采集人脸特征**（老人只以假名化 `elder_id` 出现）。
- **闭环参数**（`config/health_rules.yaml` + `task_manager_node`）：
  - 巡检：8 个航点（`corridor_east → rehab_door → rehab_end → bedroom_door → bedside → living → medicine_desk → home`）；到点判定 0.35 m / 0.3 rad；单点超时 90 s；失败 3 次/100 s 中止并返回起点。
  - 吃药提醒：`medicine_desk` 取药点 → 老人房间；`ack_timeout_s` 15 s → `escalated`。
  - 健康告警：连续 3 次越阈且持续 ≥5 s 才 `pending_confirm`；15 s 未确认 → `escalated`；连续 3 次正常 → `resolved`；同类 60 s 冷却。
- **来源 / 致谢**：见 `docs/CREDITS.md`；证据见 `docs/evidence/`。

## 已知限制

- 没有机械臂：本目录做的是 **疗养院 5 区 + 底盘 base_only（TurtleBot3 Waffle）**，8 个航点；另一版居家口径（单机械臂 + 固定托盘、7 m×5 m 两室、P0–P3 四航点、总高 1.0–1.25 m）不在本目录，其代码单独放在 [`home_care/`](home_care/README.md)，两版并存、尚未合流（见 `docs/iterations.md` 末尾）。
- 12-27 场景 2「医生通知 → 机器人找到行动不便老人并带路去康复中心」未实现；BLE 手环为模拟数据、无加密协议实现；药盒颜色识别已作为 `vision_node` 的可选 `medbox_roi` 分支接入（默认关闭，需按相机安装位置标定 ROI），只做颜色辅助校验、不做药名/条码识别。
- 服药提醒同一时刻只支持一位老人一条未完成提醒（单槽设计，遇忙提示 `med_busy` 而不是覆盖）；确认后 `med_cooldown_s`（默认 300 s）内同一老人不可再次提醒（`med_cooldown`），这是防重复给药的保护而非定时排程。
- 手环离线超过 `offline_escalate_s`（默认 300 s）只发"监测中断"告警（`kind=device`，仅护理端可签收），不会自动联系家属或派车。
- 网页控制台默认只绑定 `127.0.0.1:5000`，无登录鉴权，仅用于本机演示。
- 手环数据由 `band_sim_node` 模拟（不接真实 BLE 手环）；`vision_node` 只统计人脸数量，不做身份识别。
- 诊断阈值来自 `config/health_rules.yaml`，仅用于演示，不是医疗标准。
