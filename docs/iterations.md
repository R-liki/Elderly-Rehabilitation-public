# 迭代记录（docs/iterations.md）

本文件记录「颐护智伴 · 疗养院版」从零到可交付的 5 轮迭代：每轮做了什么、发现了什么问题、怎么改、用什么证据验证。所有数字都来自本仓库脚本的实测输出，原始日志见 `docs/evidence/`。

口径基线：疗养院 5 区（中间走廊一侧卧室 + 康复中心，另一侧公共娱乐区 + 服务台/机器人服务台），TurtleBot3 Waffle（base_only，无机械臂），三幕 = 定点巡检 → 吃药提醒（确认 / 超时升级）→ 健康异常（降噪 / 确认 / 升级），应急只通知不前往。

---

## 第 1 轮：从 0 搭出可运行的三包骨架 + 场景 + 地图

**目标**：把世界、地图、消息、核心状态机、节点、看板、测试一次立起来，先保证 `colcon build` 和单元测试能过，不追求全链路。

**做了什么**

- 三个包：
  - `nursing_care_interfaces`：`BandData` / `HealthAlert` / `MedicationTask` 三条消息。
  - `nursing_care`：纯 Python 核心层 `core/{scheduler, health, medication, patrol, vision, storage, dashboard_state, config}` + 薄封装节点 `nodes/{band_sim_node, health_monitor_node, med_reminder_node, task_manager_node, dashboard_node, vision_node}` + `sim/` 离线演示 + `web/dashboard.html` 看板 + `config/{elders, health_rules, waypoints}.yaml` + 10 个测试文件（43 条）。
  - `nursing_care_gazebo`：`worlds/nursing_home.world`、`maps/nursing_map.{pgm,yaml}`（260×228 @ 0.05 m）、`config/nav2_params.yaml`、`models/nursing_elder_wheelchair/`、三个 launch（`gazebo_world` / `navigation` / `full_demo`）。
- 场景唯一真源 `tools/layout.py`（外墙 12.4 m × 10.8 m、墙高 2.4 m、4 个门洞/开口、5 块地板、分药台、服务台、充电桩、家具、4 个药盒），由 `build_world.py` 生成 SDF（13 个 `<include>` = `sun` + 12 个命名实体，其中卧床老人用 Fuel `TrolleyBedPatient`，轮椅老人用自建模型引用 Fuel `PatientWheelChair` 网格），`generate_map.py` 导出占据栅格，`check_geometry.py` 做净空 / 门宽 / A* 可达校验。
- 环境：`fetch_models.py` 下载 9 个 Fuel 官方模型（约 12 MB，`.gitignore` 排除）；Gazebo 插件通过命令行加载（`libgazebo_ros_init.so`、`libgazebo_ros_factory.so`），不写进 world。
- 测试与工具：`tools/smoke_core_ros.py`（无 Gazebo，走控制台 HTTP API，12 项检查）、`sim/dry_run_demo.py`（纯 Python 三幕自检）。

**本轮结果**：`colcon build` 3 包通过；`pytest` 43 passed；`smoke_core_ros.py` 12/12；`check_geometry.py` 全过（当时路径总长 47.03 m，漏了 home 出发段）。

**遗留**：从未在 Gazebo+Nav2 里真跑过；`nav2_params.yaml` 局部代价地图同时挂 `obstacle_layer` 和 `voxel_layer`；`GAZEBO_MODEL_PATH` 缺 TurtleBot3 网格路径。

---

## 第 2 轮：全链路联调（Gazebo + Nav2 + 核心栈）与冷启动竞态修复

**目标**：`full_demo.launch.py` 真正把巡检交给 Nav2 走完 8 个航点。

**第一次联调发现的问题**

1. **Nav2 比机器人先激活**：`controller_server` 在 robot 还没 spawn 时就报缺 odom TF（`1798737499.11` 起 vs robot spawn `1798737500.92`，diff_drive 发 odom TF `1798737501.57`）。
2. **任务早于 bt_navigator 就绪**：`med_remind` 触发时 `bt_navigator` / `planner` 尚未 `active`，但 `task_manager` 的 `server_is_ready()` 已经为真 → goal 被拒 → 只重试一次 → `med_remind` 判 `failed`。
3. **Waffle 网格不可见**：`No mesh specified`——`GAZEBO_MODEL_PATH` 少 `turtlebot3_gazebo/models`。
4. **Nav2 参数警告**：`current_goal_checker` / `current_progress_checker` 未显式指定。

**修复**

- `task_manager_node`：加 `nav_max_retries`（3）、`nav_retry_backoff_s`（2.0）、`_nav_retry_at` 时间退避——被拒/中止后等退避再重发，有上界。
- `gazebo_world.launch.py`：`GAZEBO_MODEL_PATH` 补 `turtlebot3_gazebo/models`（`tb3_share` 上移）。
- `full_demo.launch.py`：新增并透传 `ack_timeout_s`。
- `nav2_params.yaml`：显式 `current_goal_checker: general_goal_checker`、`current_progress_checker: progress_checker`（Humble 仍打印一次无害 WARN）。

**验证**

- 全链路巡检：`/tmp/full_demo.log`（证据摘录 `docs/evidence/full_demo_patrol_ok_log_excerpt.txt`）——`patrol start 1798737757.13 → finished ok=True 1798737964.30`，**8/8 航点、207.2 s**，`Reached the goal!`×8、`Goal succeeded`×8；各航点累计用时 20.7 / 32.7 / 50.1 / 97.7 / 111.7 / 140.7 / 176.0 / 207.2 s（限速 0.22 m/s）。
- 冷启动短跑（`docs/evidence/full_demo_verify_short.txt`）：launch 后 4 s 就点巡检 → `navigate_to_pose failed for waypoint 'corridor_east', retry 1/3 in 2.0s` → 退避成功 → `progress 1 corridor_east`；`mesh_errors=0`。

**遗留**：代码里还有一批一致性/边界问题靠人工看没看全 → 进入第 3 轮子代理独立审查。

---

## 第 3 轮：独立子代理审查（30.7 KB 报告）→ 修完 P1×7 + P2 多数项

**方式**：派一个只读子代理（独立上下文）通读全部源码、配置、测试、文档，不改代码、不启动 Gazebo，产出 `docs/reviews/round1_subagent_review.md`。结论：**无 P0；P1×7；P2×15**。

**P1 与修复**

| 编号 | 问题 | 修复 |
|---|---|---|
| P1-01 | `task_manager` 用单个 bool `_alert_paused`，多位老人告警互相覆盖、提前恢复 | 新增 `scheduler.AlertPauseSet`：按 `elder_id` 记录挂起（`pending_confirm/escalated` 挂、`acknowledged/resolved` 放），集合从空变非空才暂停，清空才恢复；`_alert_holds.clear()` 管 reset |
| P1-02 | 健康告警 ack 后仍持续异常不再告警；"老人我没事"可签收 emergency | `health.py` 新增 `renotify_after_ack_s`（默认 60 s）：`acknowledged` 后异常持续 → 再次 `escalated`；`acknowledge()` 拒绝对 `level==emergency` 且 `source!="caregiver"` 的确认；`dashboard.html` 对 emergency 隐藏"我没事"按钮 |
| P1-03 | 调度 `_start_next` 先无条件取 `suspended`，高优先级新任务被挂起的低优先级巡检挡住（优先级反转） | 改为 `min(suspended + queue, key=(priority, seq))`；旧测试把反转写死了，一并改期望并加 `test_alert_pause_set_tracks_each_elder` |
| P1-04 | `MedicationFlow` 单活跃，第二次 `start` 把未确认的提醒静默归档；`med_reminder` 只认 `active.task_id` | `has_unfinished()`；`start()` 在未完成时抛 `RuntimeError`；节点收到 `med_command` 遇忙发 `med_busy` 事件提示而不是覆盖；`acknowledge(...task_id=)` 校验 task_id |
| P1-05 | Nav2 goal 超时重试未取消旧 goal（旧 handle 被覆盖、旧回调被代次过滤） | `_cancel_nav_goal()`：`_nav_gen += 1` + `cancel_goal_async()`，重试前在 `pending` 状态先取消 |
| P1-06 | `use_sim_time` 与墙钟混用（task_manager / med_reminder / dashboard 用 `time.time()`，health 用 ROS 时钟） | 全部节点统一 `_now()` = `self.get_clock().now()`（仿真里就是仿真时间），纯 Python 模块由调用方传入时间 |
| P1-07 | 需求覆盖缺口：12-27 场景 2 escort、BLE 加密、药盒颜色识别未接节点 | 未做（超出三幕范围）：改为在 README「已知限制」逐条披露，不在代码里假装有 |

**P2 修复（已落地）**

- `health.py`：离线/无效帧清零 `bad_streak/bad_since`（断档不算"连续异常"）；`health_monitor_node.record_vital` 加 `try/except`。
- `medication.py`：新增 `fail(task_id, message, now)`；`med_reminder_node` 收到任务 `failed/cancelled` 走 `flow.fail()`。
- `storage.py`：整类重写，`RLock` + `_exec/_exec_many/_query` 封装，解决三节点独立 SQLite 连接并发写。
- `dashboard_node`：默认绑定 `127.0.0.1`；`_on_alert` 删掉重复 `add_event`；`_on_patrol_progress` 只接受 `kind` 缺省或 `patrol`；`/api/task reset` 改走 reset 话题。`dashboard_state.update_med(idle)` 清空当前提醒；`dashboard_server` 加 64 KB body 上限、`Content-Length` 解析进 `try`。
- `task_manager_node`：`_new_id` 改 `uuid4().hex[:8]` 避免毫秒取模碰撞；非 patrol 到达不再发 `patrol_progress`。
- `vision_node`：SensorDataQoS 订阅、按 `msg.step` 填行。
- `config.load_waypoints`：缺 `home` 抛 `ValueError`。
- `package.xml`：补 `std_msgs`（interfaces）、`launch/launch_ros`（nursing_care）、`ament_index_python/launch/launch_ros`（gazebo）。
- `nav2_params.yaml`：局部代价地图删掉与 `obstacle_layer` 重复订阅 `/scan` 的 `voxel_layer`，只留 `["obstacle_layer", "inflation_layer"]`。
- `sim/dry_run_demo.py`：配置路径修正（`parents[2]`）；`noisy_single_sample_ignored` 从硬编码 true 改为真断言（1 帧 mild 后 5 帧 normal 不出告警）。
- `tools/smoke_core_ros.py`：`wait_for` 条件改为任务 `state=="done"`（原 `task is None` 必超时）。
- `tools/check_geometry.py`：A* 禁斜穿墙角（对角步要两侧正交都可走）；legs 补 `home→首航点`（巡检与两条送药路线）→ 总长由 47.03 m 修正为 **58.62 m**。
- 测试：改 3 条写死旧行为的用例，新增 9 条（调度暂停集合、提醒拒忙/失败/错 task_id ack、emergency 拒老人确认、ack 后持续异常再升级、离线打断连续异常、idle 清当前提醒、waypoints 缺 home 报错）→ **43 → 52 条**。

**验证**：`colcon build` rc=0（12.6 s，3 包）；`pytest` **52 passed**；`dry_run_demo` 全 true；`smoke_core_ros.py` **12/12**；`check_geometry.py` 全过（58.62 m，8 航点净空 0.35–1.20 m，4 门宽 1.40/1.40/3.20/4.80 m）。

**遗留**：P1-07 的 3 项缺口（escort / BLE 加密 / 药盒颜色识别接节点）未实现；P2 里节点级测试、HTTP 参数校验、启动时序留到第 4 轮。

---

## 第 4 轮：启动时序稳定化 + 收尾打磨 + 文档对齐 + 推送 GitHub

**发现 / 改动**

- **退出日志干净化**：SIGINT 退出时 `band_sim_node`、`dashboard_node` 打印 `ExternalShutdownException` traceback（功能无影响）。6 个节点 `main()` 统一 `except (KeyboardInterrupt, ExternalShutdownException)`；冒烟退出日志 traceback 计数 0。
- **启动时序**：`full_demo.launch.py` 改为 Gazebo 先起 → `TimerAction(10 s)` 起 Nav2 → `TimerAction(22 s)` 起核心养护栈。原因：本机（2 核 / 4 GB 无头）上三套东西同时启动曾偶发 Nav2 lifecycle bringup 卡死（`Configuring map_server` 之后没有任何日志；或 `bt_navigator` 报 `"follow_path" action server not available after waiting for 1.00s` 后 bringup abort）——启动瞬间的 CPU 争用让 DDS 发现超过 Nav2 内部等待窗口。另注意：若上一轮的 `/tmp/full_demo*.sh` 只是 `kill -9` 了 `ros2 launch`，其 nav2 子进程会成为孤儿继续占 CPU 和节点名，后续运行必现 `Invalid frame ID "map"`；复跑前须清理干净（`pkill -9 -f nav2_`、`lifecycle_manager`、`map_server`、`amcl`、`gzserver` 等）。
- **文档对齐代码**（`docs/architecture.md`）：`band_sim` 模式 `normal/mild/emergency/offline`（无 `noisy`）、`/nursing/vision/face_count` 为 `std_msgs/Int32`、`core/vision.py` 是药盒 HSV 颜色分类库函数（未接节点）、world 为 `sun` + 12 命名实体（地面是 layout 自定义 `ground` box，不是 `ground_plane`）、看板默认绑定 `127.0.0.1`；补充 `AlertPauseSet`、`renotify_after_ack_s`、emergency 仅护理端可确认、`med_busy`、重试前取消旧 goal、ROS 时钟统一口径。
- **新写**：`docs/iterations.md`（本文件）、`CHANGELOG.md`。
- **刷新**：`README.md`、`docs/metrics.md` 数字与已知限制；`docs/evidence/` 用第 4 轮真实输出覆盖（`pytest_52_passed.txt`、`check_geometry_output.txt`、`smoke_core_output.txt`、`colcon_build_summary.txt`、新增 `full_demo_round4_patrol_ok.txt`）。
- **推送**：GitHub 私有仓库 `R-liki/Elderly-Rehabilitation` 的 `main` 分支（本地先做 2 个 commit：代码与场景 / 文档与证据，再经 GitHub 接口推送）。

**本轮验证**

| 项 | 结果 | 证据 |
|---|---|---|
| `colcon build`（3 包） | rc=0，3 packages finished [6.38s] | `evidence/colcon_build_summary.txt` |
| `pytest test -q` | 52 passed in 1.24s | `evidence/pytest_52_passed.txt` |
| `tools/check_geometry.py` | ALL PASSED，总长 58.62 m | `evidence/check_geometry_output.txt` |
| `tools/smoke_core_ros.py` | 12/12，退出无 traceback | `evidence/smoke_core_output.txt` |
| `full_demo.launch.py gui:=false` 巡检 | `patrol_e65a6c9c` 8/8，`ok=True`，**230.5 s**，0 次重试 | `evidence/full_demo_round4_patrol_ok.txt` |

---

## 第 5 轮（2026-12-31）：核心模型全面优化 + 二次 GitHub 调研

**目标**：不改主题设定，把三套状态机和周边（存储、看板、视觉、配置、launch）按「安全边界 + 可观测 + 可恢复」系统性加强；用 `gh api` + 浅克隆复核 8 个同类 GitHub 仓库，只吸收和本项目边界一致的工程手法。

**调研（详见 `docs/github_survey.md` 二次调研一节）**：`Tartistbz/ros2-indoor-patrol`（重试/超时看门狗/stop_on_failure/状态服务）、`sameernaeem24/ros2-autonomous-navigation`（Nav2 生命周期 keepalive）、`zyyo1999-ship-it/fishbot-nav2-patrol`（安全监测与 `/cmd_vel` 分层）、`EnternalBlue07/CAREMATE`（真实服药状态 + 防重复给药）、`cpu25-source/medicine_reminder`（debounce/cooldown 手法）等；明确不吸收跌倒检测、人脸身份、语音、机械臂、LLM、区块链。

**改了什么**

- `core/health.py`：设备级告警（离线超时 `offline_escalate_s` → `kind=device` 的 escalated 告警，仅护理端可签收；低电量节流 + 回差重申）；按老人 `health_overrides` 个体化阈值；`alert_history()`；`HealthAlert.kind` + `with_overrides` 校验；`HealthConfig.validate()` 防止阈值互相矛盾。
- `core/medication.py`：`cooldown_s` 防重复给药（按老人）；`fail()`；`adherence_stats()`；有界历史。
- `core/patrol.py`：`skip()` / `mark_failed()`、每航点统计、`outcome` 与 `skipped`/`stats` 报告字段。
- `core/scheduler.py`：`cancel(task_id)`；有界 `_seen`。
- `core/storage.py`：`patrol_reports` 表与索引、`record_patrol_report` / `recent_patrol_reports`、`alert_history()`、`vitals_since()`、`prune_vitals()`。
- `core/dashboard_state.py` + `web/dashboard.html`：告警历史、依从性、设备告警横幅、巡检跳过/outcome、药盒识别、`task_id` 精确 ack。
- `core/vision.py` + `nodes/vision_node.py`：置信度/槽位校验纯函数；可选的 `medbox_roi` 分支（默认关，仍不做人脸身份）。
- 节点：`task_manager_node`（`skip_failed_waypoints`、`cancelled` 只停止当前执行任务、跳过也落库、reset 清报告）、`med_reminder_node`（`med_cooldown_s` + `med_cooldown` 事件）、`health_monitor_node`（`alert_kind` 事件字段）、`dashboard_node`（`kind` / `medbox` / `task_id`）。
- 配置与 launch：`health_rules.yaml` 增 `device` 段；`elders.yaml` 李爷爷 `health_overrides`；`core_stack.launch.py` 透传 5 个新参数。
- 测试：新增 `test/test_core_extended.py` 24 条；`sim/dry_run_demo.py` 增 7 项断言；`tools/smoke_core_ros.py` 增 `act2_med_cooldown_guard`（共 13 项，未在本环境重跑）。
- 文档：`README.md`、`docs/architecture.md`、`CHANGELOG.md`、`docs/github_survey.md` 同步。

**本轮验证（本环境：无 ROS 2 / Gazebo，Python 3.11 临时 venv）**

| 项 | 结果 |
|---|---|
| `pytest test -q` | **76 passed**（52 → 76） |
| `tools/check_geometry.py` | ALL GEOMETRY CHECKS PASSED（58.62 m） |
| `python -m nursing_care.sim.dry_run_demo` | `passed: true`（新增 7 项检查全 true） |
| 节点 / launch 语法 | `py_compile` 通过 |
| `colcon build` / `smoke_core_ros.py` / `full_demo.launch.py` | **未重跑**（环境无 ROS 2 / Gazebo；上一轮实测见 `docs/metrics.md`，新参数默认值保持旧行为：`skip_failed_waypoints=false`、`medbox_roi=""`） |

**仍存在的缺口**

- 节点级集成测试（多节点 + mock Nav2）仍未做；`smoke_core_ros.py` 的第 13 项检查需在有 ROS 2 的机器上复跑确认。
- `medbox_roi` 的 ROI 需按实际相机安装位置标定，仓库不给默认值。
- 单活跃服药提醒仍是单槽设计（不做定时排程/多老人并发提醒队列）。

## 与 12-31 另一版（居家版）口径的关系（未合流，仅记录）

12-31 晚另一版讨论里用户拍板的是**居家版**「颐护智伴」：单机械臂 + 固定托盘（不是第二条臂）、7 m × 5 m 客厅 + 卧室、4 个航点 P0–P3、总高 1.0–1.25 m，任务优先级与异常中断、吃药提醒—确认—未确认升级、健康告警降噪—确认—升级三条规则。本仓库按的是 **12-27 项目口径的疗养院版**（5 区、底盘 base_only、无机械臂、8 个航点、1/2/3 幕与 12-31 版的三条规则一致）。两版尚未合流，README「已知限制」已披露；是否补单机械臂 / 托盘 / 居家场景留待用户拍板。

---

## 未做 / 已知缺口（照实列）

- 12-27 场景 2「医生通知 → 机器人找到行动不便老人并带路去康复中心」未实现（三幕之外）。
- BLE 手环由 `band_sim_node` 模拟，没有真实 BLE 协议与加密实现。
- `core/vision.py` 的药盒颜色分类已作为 `vision_node` 的可选 `medbox_roi` 分支接入（默认关闭，需标定 ROI）；只做颜色辅助校验。
- 节点级 / Nav2 mock 测试、看板 HTTP 写接口的参数校验（目前部分 `ok:false` 未返回）、`renotify` 的节点级集成测试未做。
- 全链路只在云主机无头（2 核 / 4 GB）+ `gui:=false` 验证；未在带 GUI 的真机桌面验证。
