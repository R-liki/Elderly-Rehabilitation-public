# Changelog

本文件按迭代轮次记录可交付版本的变化。更详细的「发现 → 修复 → 验证」见 `docs/iterations.md`，原始输出见 `docs/evidence/`。

## [v0.5.0] — 2026-12-31（第 5 轮：核心模型全面优化 + 二次 GitHub 调研）

### 新增
- **健康告警模型**（`core/health.py`）：设备级告警（手环离线超 `offline_escalate_s` → `kind=device` 的 escalated 告警，仅护理端可签收；低电量节流 + 回差重申）；按老人 `health_overrides` 个体化阈值（同一套校验，避免覆盖成自相矛盾的阈值）；`HealthMonitor.alert_history()` 告警历史（含已解除）；`HealthAlert.kind` 字段（`vitals｜device`）。
- **服药模型**（`core/medication.py`）：确认后的按老人防重复给药冷却 `cooldown_s`（节点参数 `med_cooldown_s`，默认 300 s，`med_cooldown` 事件）；`adherence_stats()` 依从性统计（`confirmed/escalated/failed/total/adherence_rate`）；有界历史 `history_max`。
- **巡检模型**（`core/patrol.py`）：`skip()` / `mark_failed()` 跳过语义、每航点 `success/fail/skip` 统计、报告 `outcome=completed｜completed_with_skips｜failed` + `skipped`/`stats`。
- **调度**（`core/scheduler.py`）：`cancel(task_id)` 按 id 取消（当前/排队/挂起），有界去重集合。
- **存储**（`core/storage.py`）：`patrol_reports` 表 + 索引、`record_patrol_report` / `recent_patrol_reports`、`alert_history()`、`vitals_since()`、`prune_vitals()` 保留期裁剪。
- **看板**（`core/dashboard_state.py`、`web/dashboard.html`）：`alert_history` 告警记录（含已解除）、`med_adherence` 依从性、设备告警横幅（不显示"我没事"按钮）、巡检报告显示跳过与 `outcome`、药盒识别结果（仅当 `medbox_roi` 开启）、服药确认带 `task_id`。
- **视觉**（`core/vision.py`、`nodes/vision_node.py`）：`majority_color_with_confidence` / `slot_colors_from_strip` / `verify_medbox_observation`；`vision_node` 新增可选 `medbox_roi` 分支（归一化四槽条带 → 分类四槽颜色并发 `/nursing/vision/medbox`），默认关闭，仍不做人脸身份识别。
- **节点/配置**：`task_manager_node` 新增 `skip_failed_waypoints` 参数；`med_reminder_node` 新增 `med_cooldown_s`；`core_stack.launch.py` 透传 `nav_timeout_s / nav_max_retries / skip_failed_waypoints / med_cooldown_s / medbox_roi`；`config/health_rules.yaml` 增 `device` 段；`config/elders.yaml` 李爷爷加 `health_overrides`（`hr_high 115 / hr_low 48`）。
- **测试**：新增 `test/test_core_extended.py`（24 条），覆盖上述行为；`sim/dry_run_demo.py` 增加防重复给药、送药失败、依从性、手环离线设备告警、巡检跳过等断言。
- **文档**：`docs/github_survey.md` 二次调研（clone 验证 8 个仓库）与采纳/不采纳清单；`docs/architecture.md`、`README.md` 同步新行为。

### 修复
- `task_manager_node`：`cancelled` 事件只在被取消的是当前执行任务时才 `_stop_execution()`，取消排队/挂起任务不再误取消正在跑的导航目标；`skip` 的航点也写入 `patrol_logs`；`_patrol_reports` 在 reset 时清空。
- `dashboard_node`：`/api/med/ack` 透传可选 `task_id`；订阅 `/nursing/vision/medbox` 写入看板 `vision.medbox`；`HealthAlert.kind` 透传到看板。
- `core/config.py`：`load_waypoints` 校验坐标必须为有限数值（`abc`/`inf` 直接报错）；`Elder` 拒绝空 `device_id` 并校验 `health_overrides` 类型。
- `health_monitor_node`：事件 payload 增加 `alert_kind`（不让 `kind` 被 `vitals|device` 顶掉）。

### 验证
- `pytest test -q`：**76 passed**（52 → 76，新增 24 条）。
- `tools/check_geometry.py`：ALL GEOMETRY CHECKS PASSED（58.62 m，8 航点 0.35–1.20 m，4 门洞 1.40/1.40/3.20/4.80 m）。
- `python -m nursing_care.sim.dry_run_demo`：`passed: true`（新增 7 项检查全部 true）。
- 说明：本轮环境无 ROS 2 / Gazebo，`colcon build`、`smoke_core_ros.py`、`full_demo.launch.py` **未重跑**（上一轮实测数字仍见 `docs/metrics.md`）；节点与 launch 文件已用 `py_compile` 校验语法。

## [v0.4.0] — 2027-01-01（第 4 轮：收尾打磨、文档对齐、证据刷新）

### 新增
- `docs/iterations.md`（4 轮迭代记录）、`CHANGELOG.md`（本文件）。
- `docs/reviews/round1_subagent_review.md` 对应的修复清单已全部落地并在 `docs/iterations.md` 第 3 轮逐条映射。

### 变更
- 全部 6 个节点 `main()` 捕获 `rclpy.executors.ExternalShutdownException`，SIGINT 退出不再打印 traceback。
- `full_demo.launch.py`：启动顺序改为 Gazebo → 10 s 后 Nav2 → 22 s 后核心养护栈（`TimerAction`），避免 Gazebo 加载/机器人 spawn 与 Nav2 lifecycle bringup 抢 CPU 导致 DDS 发现超时（本机曾偶发 `Configuring map_server` 卡住、`bt_navigator` 报 `follow_path action server not available after waiting 1.00s`）。
- `docs/architecture.md` 对齐代码：`band_sim` 模式 `normal/mild/emergency/offline`（无 `noisy`）、`/nursing/vision/face_count` 为 `std_msgs/Int32`、`core/vision.py` 为药盒 HSV 颜色分类库函数（未接节点）、world 为 `sun` + 12 命名实体（地面是自定义 `ground` box 而非 `ground_plane`）、看板默认 `127.0.0.1`；补充 `AlertPauseSet`、`renotify_after_ack_s`、emergency 仅护理端可确认、`med_busy`、重试前取消旧 goal、ROS 时钟统一口径。
- `README.md`、`docs/metrics.md` 刷新实测数字（52 passed、58.62 m 等）与已知限制。

### 修复
- 无新增功能修复；本轮为上一轮审查修复的验证与文档收口。

### 验证
- `colcon build` 3 包通过；`pytest` 52 passed；`smoke_core_ros.py` 12/12 且退出无 traceback；`full_demo.launch.py gui:=false` 巡检 `patrol_e65a6c9c` 8/8 `ok=True`，230.5 s，0 次重试（`docs/evidence/full_demo_round4_patrol_ok.txt`）；`check_geometry.py` 全过（58.62 m）。

## [v0.3.0] — 2027-01-01（第 3 轮：子代理独立审查 → P1×7 + P2 多数项修复）

### 修复（P1）
- 告警挂起改为按老人维度的 `AlertPauseSet`，多老人告警不再互相覆盖。
- 健康告警：`acknowledged` 后仍持续异常满 `renotify_after_ack_s`（60 s）再次 `escalated`；`emergency` 拒绝 `source=elder` 的确认；看板对 emergency 隐藏"我没事"按钮。
- 调度 `_start_next` 从 `suspended + queue` 取 `(priority, seq)` 最小者，修复优先级反转。
- 服药提醒单活跃：`has_unfinished()` 时 `start()` 抛错、节点发 `med_busy`，不再静默覆盖未确认提醒；`acknowledge` 支持 `task_id` 校验、新增 `fail()`。
- Nav2 重试前先 `cancel_goal_async()` 并递增代次，旧 goal 不再悬挂。
- 全部节点统一用 ROS 时钟（`use_sim_time` 下即仿真时间），不再混用 `time.time()`。

### 修复（P2）
- 离线/无效帧清零异常连续计数；`record_vital` 加 try/except。
- `storage.py` 重写：`RLock` + 统一读/写封装。
- 看板：默认 `127.0.0.1`；`_on_alert` 去重事件；仅 patrol 进度上卡；`/api/task reset` 走 reset 话题；`update_med(idle)` 清空当前提醒；HTTP body 上限 64 KB、`Content-Length` 解析容错。
- `task_manager`：`uuid4` 任务 ID；非 patrol 到达不发 `patrol_progress`。
- `vision_node`：SensorDataQoS、按 `msg.step` 填行。
- `config.load_waypoints` 校验 `home`；`package.xml` 补依赖（`std_msgs`、`launch`/`launch_ros`、`ament_index_python`）。
- `nav2_params.yaml`：局部代价地图删掉重复订阅 `/scan` 的 `voxel_layer`。
- `tools/check_geometry.py`：A* 禁斜穿墙角；补 `home→首航点` 段（总长 47.03 → 58.62 m）。
- `sim/dry_run_demo.py`：配置路径修正；噪声过滤断言改为真断言。
- `tools/smoke_core_ros.py`：等待任务 `state=="done"`。
- 测试 43 → 52 条（改 3 条写死旧行为的用例，新增 9 条）。

### 未做
- P1-07：12-27 场景 2 escort、BLE 加密、药盒颜色识别接节点——超出三幕范围，改为 README「已知限制」披露。

## [v0.2.0] — 2027-01-01（第 2 轮：全链路联调）

### 修复
- `task_manager_node`：Nav2 目标被拒/中止后按 `nav_retry_backoff_s`（2.0 s）退避重试，最多 `nav_max_retries`（3）次。
- `gazebo_world.launch.py`：`GAZEBO_MODEL_PATH` 补 `turtlebot3_gazebo/models`，修复 Waffle 网格不可见（`No mesh specified`）。
- `full_demo.launch.py`：新增并透传 `ack_timeout_s`。
- `nav2_params.yaml`：显式 `current_goal_checker` / `current_progress_checker`。

### 验证
- `full_demo.launch.py gui:=false` → `start_patrol`：Nav2 `NavigateToPose` 走完 8/8 航点，任务 `ok=True`，207.2 s；冷启动 4 s 内点巡检触发 retry 1/3 后成功；`mesh_errors=0`。

## [v0.1.0] — 2027-01-01（第 1 轮：项目骨架）

### 新增
- 三个包 `nursing_care_interfaces` / `nursing_care` / `nursing_care_gazebo`。
- 5 区疗养院布局真源 `tools/layout.py` → `worlds/nursing_home.world`（13 include：`sun` + 12 命名实体）、`maps/nursing_map`（260×228 @ 0.05 m）、`check_geometry.py`、`fetch_models.py`（9 个 Fuel 模型）、`smoke_core_ros.py`（12 项）。
- 6 个节点 + 纯 Python 核心层 + 网页看板 + 10 个测试文件（43 条）。
