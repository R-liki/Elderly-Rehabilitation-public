# 实测指标（2027-01-01）

环境：云主机 Ubuntu 22.04，2 核 / 4 GB RAM，无显示器（`gui:=false`），ROS 2 Humble + Gazebo Classic 11.10.2 + Nav2 Humble。
所有数字都来自本表所列命令的实际输出，原始输出存 `docs/evidence/`。

## 0. 第 5 轮复测（2026-12-31，本环境无 ROS 2 / Gazebo）

| 项目 | 命令 | 结果 |
|---|---|---|
| 单元测试 | `pytest test -q`（11 个文件） | **76 passed**（第 4 轮为 52 passed；新增 `test/test_core_extended.py` 24 条） |
| 几何校验 | `python3 tools/check_geometry.py` | ALL GEOMETRY CHECKS PASSED（58.62 m，8 航点 0.35–1.20 m，4 门洞 1.40/1.40/3.20/4.80 m） |
| 离线三幕演练 | `python3 -m nursing_care.sim.dry_run_demo` | `passed: true`（新增防重复给药、送药失败、依从性、手环离线设备告警、巡检跳过 7 项断言） |
| 节点/launch 语法 | `python -m py_compile` | 通过 |

说明：本轮没有 ROS 2 / Gazebo 环境，`colcon build`、`smoke_core_ros.py`、`full_demo.launch.py` **未重跑**；下表 2–6 节仍是第 4 轮（2027-01-01）云主机实测值。`smoke_core_ros.py` 本轮新增第 13 项检查 `act2_med_cooldown_guard`，需在有 ROS 2 的机器上复跑确认。

## 1. 编译与单测（第 4 轮实测）

| 项目 | 命令 | 结果 | 证据 |
|---|---|---|---|
| 编译 3 个包 | `colcon build --symlink-install --cmake-args -DPython3_EXECUTABLE=/usr/bin/python3` | 3 packages finished [6.38s]，rc=0 | `evidence/colcon_build_summary.txt` |
| 单元测试 | `pytest test -q`（`nursing_care/test`，第 4 轮 10 个文件 / 第 5 轮 11 个文件） | 第 4 轮 **52 passed in 1.24s**；第 5 轮 **76 passed** | `evidence/pytest_52_passed.txt` |

测试文件：`test_config / test_dashboard_server / test_dashboard_state / test_dry_run / test_health / test_medication / test_patrol / test_scheduler / test_storage / test_vision`。

## 2. 场景几何（`tools/check_geometry.py`，无需 ROS）

| 航点 | 坐标 (m) | 被占半径外的净空 | 判定 |
|---|---|---|---|
| home | (4.60, −4.20) | 0.35 m | OK |
| corridor_east | (4.20, 0.00) | 1.20 m | OK |
| rehab_door | (2.60, 0.85) | 0.84 m | OK |
| rehab_end | (2.60, 4.35) | 0.77 m | OK |
| bedroom_door | (−3.10, 0.85) | 0.84 m | OK |
| bedside | (−4.65, 3.05) | 0.45 m | OK |
| living | (−3.20, −2.15) | 0.55 m | OK |
| medicine_desk | (1.80, −2.15) | 0.45 m | OK |

- A* 可达路径（要求净空 > 机器人半径 0.22 m，且禁止斜穿墙角）全部连通：巡检 `home→corridor_east 4.37` / `corridor_east→rehab_door 1.95` / `rehab_door→rehab_end 3.50` / `rehab_end→bedroom_door 8.77` / `bedroom_door→bedside 2.86` / `bedside→living 5.80` / `living→medicine_desk 5.96` / `medicine_desk→home 3.60` m；送药路线 `home→medicine_desk 3.60` + `medicine_desk→bedside 8.65`、`medicine_desk→living 5.96` m；**合计 58.62 m**（第 3 轮修正：补 `home` 出发段、A* 禁斜穿墙角；第 1 轮报的 47.03 m 少了 home 段）。
- 门洞/开口：`door_bedroom 1.40 m`、`door_rehab 1.40 m`、`opening_living 3.20 m`、`opening_service 4.80 m`，全部 OK。
- 证据：`evidence/check_geometry_output.txt`。

## 3. 无 Gazebo 全流程冒烟（`tools/smoke_core_ros.py`，core_stack + HTTP API）

`ros2 launch nursing_care core_stack.launch.py http_port:=5057 ack_timeout_s:=3.0`，**12 / 12 PASS**：

```
boot_elders_online / act1_patrol_complete(visited=8/8) / act2_med_reminding / act2_med_timeout_escalated
act2_med_confirmed / act3_mild_pending_confirm / act3_mild_acknowledged / act3_mild_resolved
act3_emergency_escalated / act3_emergency_acknowledged / act3_emergency_resolved / reset_clears_state
```

证据：`evidence/smoke_core_output.txt`（第 4 轮：12/12，进程 SIGINT 退出日志无 traceback）。

## 4. Gazebo 场景（`gazebo_world.launch.py gui:=false`）

- world 加载 13 个 `<include>`：`sun` + 12 个命名实体（`elder_li_bed`=TrolleyBedPatient、`elder_wang_wheelchair`=自制轮椅老人、`bedside_table`、`cabinet_bedroom`、`cabinet_rehab`、`rehab_table`=AdjTable、`instrument_cart`=InstrumentCart1、`rehab_visitor`=FemaleVisitorSit、`living_visitor`=MaleVisitorSit、`cabinet_living`、`bp_cart`=BPCart、`cabinet_service`）；地面是 layout 里自定义的 `ground` box 模型（不是 `ground_plane`）；Fuel 模型 9 个，`tools/fetch_models.py` 下载（不入 git）。
- 话题有数据：`/clock /scan /odom /imu /camera/image_raw /camera/camera_info /tf /tf_static /joint_states /model_states /link_states`；服务 `/spawn_entity /get_entity_state /set_entity_state /delete_entity`。
- `/scan` range_min 0.12 / range_max 3.5；`/odom` 初始 x=4.60（与 home 一致）。
- 证据：`evidence/gazebo_world_smoke_topics.txt`。

## 5. 全链路联调（`full_demo.launch.py gui:=false` → `POST /api/task {"action":"start_patrol"}`）

**最终实测（第 4 轮，2027-01-01 02:0x，`docs/evidence/full_demo_round4_patrol_ok.txt`）**

启动时序：Gazebo 世界 + TurtleBot3 spawn → 10 s 后 Nav2 bringup → 22 s 后核心养护栈（5 个 Python 节点）。`/api/state` 约 28–29 s 后可访问，此时 Nav2 已 active。

| 项 | 值 |
|---|---|
| 巡检任务 | `patrol_e65a6c9c`，`start 1798739790.05` → `finished (ok=True) 1798740020.56`，**230.5 s**（任务自报 `duration_s = 195.5 s`） |
| Nav2 目标 | `Reached the goal!` × 8，`Goal succeeded` × 8（8/8 航点全部由 NavigateToPose 走完） |
| 航点到达用时（自 start 起，s） | 24.8 / 39.0 / 59.1 / 117.1 / 133.5 / 166.7 / 203.8 / 230.4 |
| 重试次数 | `navigate_to_pose failed` = **0** |
| 巡检报告 | `visited = [corridor_east, rehab_door, rehab_end, bedroom_door, bedside, living, medicine_desk, home]`（8/8） |

限速 `max_vel_x = max_speed_xy = 0.22 m/s`；230 s 走完 8 段（含原地转向与减速对位）。

**历史记录**

- 第 2 轮（修复后首跑，`evidence/full_demo_patrol_ok_log_excerpt.txt`）：`patrol_37757114` 207.2 s，8/8 ok=True；当时 Gazebo/Nav2/核心栈同时启动。
- 第 2 轮冷启动短跑（`evidence/full_demo_verify_short.txt`）：launch 后 4 s 点巡检 → 首次 goal 被拒（Nav2 尚未完全 active）→ `navigate_to_pose failed for waypoint 'corridor_east', retry 1/3 in 2.0s` → 退避重试成功；`No mesh specified` 计数 = 0。
- 第 4 轮排查发现：本机（2 核 / 4 GB 无头）上若 Gazebo、Nav2、核心栈同时启动，Nav2 的 lifecycle bringup 偶发卡住（`Configuring map_server` 无响应，或 `bt_navigator` 报 `"follow_path" action server not available after waiting for 1.00s`），根因是启动瞬间 CPU 争用造成 DDS 发现超时；且被 `kill -9` 的旧 launch 子进程若未清理，同名节点并存会让后续运行必现 TF 缺 `map`。**处理**：`full_demo.launch.py` 改为 Gazebo 先起、Nav2 `TimerAction(10 s)`、核心栈 `TimerAction(22 s)`；复跑前清理全部旧 ROS/Gazebo 进程。改后 1 次完整跑通（上表）。

## 6. 复现命令

```bash
# 单测
cd nursing_care_ws/src/nursing_care && PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 PYTHONPATH=$PWD:$PYTHONPATH /usr/bin/python3 -m pytest test -q
# 几何
/usr/bin/python3 tools/check_geometry.py
# 冒烟（无 Gazebo）
/usr/bin/python3 tools/smoke_core_ros.py
# 全链路（无头）；起完后另一终端：curl -s -X POST localhost:5000/api/task -d '{"action":"start_patrol"}' -H 'Content-Type: application/json'
ros2 launch nursing_care_gazebo full_demo.launch.py gui:=false
```

> 说明：`controller_server` 启动时会打印一次 `No goal checker was specified in parameter 'current_goal_checker'`（已在 `nav2_params.yaml` 设置该参数，仍出现，属 Nav2 Humble 的无害告警，目标照常判定到达）；`Behavior Tree tick rate 100.00 was exceeded!` 在低配无头机器上偶发，属 BT 引擎节流告警，不影响到达。
