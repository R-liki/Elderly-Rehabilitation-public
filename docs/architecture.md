# 架构说明

## 1. 分层

| 层 | 位置 | 内容 |
|---|---|---|
| 接口层 | `nursing_care_interfaces/msg` | `BandData`（手环样本）、`HealthAlert`（告警状态）、`MedicationTask`（服药任务状态） |
| 纯逻辑层 | `nursing_care/core` | `scheduler`(优先级队列/抢占/挂起/按 id 取消 + `AlertPauseSet`)、`health`(告警状态机：体征告警 + 手环离线/低电量设备告警 + 按老人阈值覆盖)、`medication`(服药流程状态机 + 防重复给药冷却 + 依从性统计)、`patrol`(巡检进度 + 每航点统计 + 跳过/结果判定 + 报告)、`vision`(药盒 HSV 颜色分类 + 置信度/槽位校验，已接入可选 `vision_node` 的 `medbox_roi` 分支)、`storage`(SQLite，含 `patrol_reports` 表与生命体征裁剪)、`dashboard_state`(看板聚合，含告警历史与依从性)、`config`(YAML 读取 + 校验，含老人个体阈值 `health_overrides`) |
| ROS 节点层 | `nursing_care/nodes` | 6 个节点 + `util`，只做订阅/发布/定时器封装（每个逻辑都不在回调里写业务规则） |
| 看板层 | `nursing_care/web/dashboard.html` + `core/dashboard_server.py` | 标准库 `ThreadingHTTPServer`（不依赖 Flask），提供页面 + JSON API |
| 仿真层 | `nursing_care_gazebo` | world / map / Nav2 参数 / 轮椅老人模型 / 三个 launch |
| 工具层 | `tools/` | 布局真源 `layout.py` → `build_world.py` / `generate_map.py` / `check_geometry.py` / `fetch_models.py` / `smoke_core_ros.py` |

## 2. 节点

| 节点 | 可执行 | 订阅 | 发布 | 职责 |
|---|---|---|---|---|
| `band_sim` | `band_sim_node` | `/nursing/sim/band_command`, `/nursing/sim/reset` | `/nursing/band` (`BandData`) | 按 `config/elders.yaml` 生成 2 位老人的手环样本（1 Hz）；可被看板强制成 `normal / mild / emergency / offline` 四种模式 |
| `health_monitor` | `health_monitor_node` | `/nursing/band`, `/nursing/health_ack`, `/nursing/sim/reset` | `/nursing/health_alert` (`HealthAlert`，含 `kind=vitals｜device`), `/nursing/event` | 跑 `HealthMonitor` 告警状态机（体征降噪确认升级 + 手环离线/低电量设备告警 + 按老人阈值覆盖）；写 SQLite（老人档案 / 生命体征 / 告警） |
| `med_reminder` | `med_reminder_node` | `/nursing/med_command`, `/nursing/med_ack`, `/nursing/task_state`, `/nursing/sim/reset` | `/nursing/med_task` (`MedicationTask`), `/nursing/task_command`, `/nursing/event` | 服药流程状态机：收到触发 → 发 `med_remind` 任务 → 等 `task_state.done` → `reminding` → 超时 `escalated` → 确认 `confirmed`；未完成时再触发发 `med_busy`，确认后冷却期内再触发发 `med_cooldown`（`med_cooldown_s`，默认 300 s） |
| `task_manager` | `task_manager_node` | `/nursing/task_command`, `/nursing/health_alert`, `/nursing/sim/reset` | `/nursing/task_state`, `/nursing/patrol_progress`, `/nursing/patrol_report`, `/nursing/event` | 优先级调度；`nav_mode=nav2` 时逐个航点调 `nav2_msgs/action/NavigateToPose`，`sim` 时按 `sim_step_s` 虚拟推进；收到 `pending_confirm/escalated` 告警暂停当前任务，`acknowledged/resolved` 后恢复；`skip_failed_waypoints:=true` 时巡检跳过的航点记 `skipped` 并继续本轮，巡检报告写入 SQLite `patrol_reports` |
| `dashboard` | `dashboard_node` | 几乎所有 `/nursing/*` 话题（含 `/nursing/vision/face_count` 与 `/nursing/vision/medbox`） | `/nursing/sim/band_command`, `/nursing/health_ack`, `/nursing/med_command`, `/nursing/med_ack`, `/nursing/task_command`, `/nursing/sim/reset` | HTTP 服务（默认 127.0.0.1:5000，可用参数 http_host:=0.0.0.0 暴露到局域网）+ `DashboardState` 聚合 |
| `vision`（可选） | `vision_node` | `/camera/image_raw`（参数 `image_topic`，SensorDataQoS） | `/nursing/vision/face_count` (`std_msgs/Int32`)，`medbox_roi` 非空时另发 `/nursing/vision/medbox` (`String` JSON) | 只输出人脸数量（OpenCV Haar 级联），不做身份识别、不存特征（隐私口径：假名化 + 不采集人脸特征）；`medbox_roi` 为归一化 `x0,y0,x1,y1` 四槽条带时，用 `core/vision` 分类四槽颜色并发置信度，默认关闭 |

## 3. 话题（`nursing_care/topics.py`）

| 话题 | 类型 | 说明 |
|---|---|---|
| `/nursing/band` | `BandData` | 手环样本（device_id, heart_rate, spo2, battery, online） |
| `/nursing/health_alert` | `HealthAlert` | 告警状态变化（elder_id, state, level, kind, heart_rate, spo2, message）；`kind` 区分 `vitals`（体征）与 `device`（监测中断） |
| `/nursing/health_ack` | `String` JSON | 陪护确认 `{elder_id, source}` |
| `/nursing/med_command` | `String` JSON | 触发服药提醒 `{elder_id, med_name, slot_color}` |
| `/nursing/med_task` | `MedicationTask` | 服药任务状态机快照 |
| `/nursing/med_ack` | `String` JSON | 服药确认 `{elder_id, source?, task_id?}`（带 `task_id` 时精确匹配当前提醒） |
| `/nursing/task_command` | `String` JSON | `start_patrol / return_home / enqueue / cancel（可带 task_id 精确取消）/ reset` |
| `/nursing/task_state` | `String` JSON | 任务快照（task_id, kind, state: running/done/failed/cancelled…） |
| `/nursing/patrol_progress` | `String` JSON | 巡检进度（index, total, waypoint） |
| `/nursing/patrol_report` | `String` JSON | 一轮巡检完成后的报告 |
| `/nursing/event` | `String` JSON | 事件流（看板「事件」列表） |
| `/nursing/sim/band_command` | `String` JSON | 看板→手环模拟器：强制模式 `{elder_id, mode}` |
| `/nursing/sim/reset` | `String` JSON | 全栈复位 |
| `/nursing/vision/face_count` | `std_msgs/Int32` | 视觉人脸计数（只发数量） |
| `/nursing/vision/medbox` | `String` JSON | 药盒四槽颜色识别 `{slots:[{index,color,confidence}], ts}`（仅 `medbox_roi` 非空时发布） |

## 4. 三套状态机

### 4.1 任务调度（`core/scheduler.py`）

- 优先级（数字小 = 高）：`emergency 0 > med_remind 1 > return_home 2 > patrol 3 > 其它 9`（`emergency` 只是优先级表占位，任务管理器不会因告警派机器人前往）。
- 新任务优先级 **严格高于** 当前任务 → 抢占：当前任务挂起到 suspended 栈。
- 任务结束（或被抢占任务恢复）时，从 `suspended + queue` 的并集里按 `(priority, seq)` 取最小者：高优先级新任务不会被先前挂起的低优先级任务挡住（2027-01-01 修复的优先级反转）。
- `pause_for_alert()` / `resume_after_alert()`：由 `AlertPauseSet` 按 **elder_id** 记录告警挂起（老人 A 确认不会在老人 B 仍在告警时恢复机器人）；集合从空变非空才暂停，清空才恢复。
- **按 id 取消**：`TaskScheduler.cancel(task_id)` 取消当前/排队/挂起中的任意一条任务；`task_manager` 只在被取消的正是当前执行任务时才停止本机执行（取消排队或挂起的任务不会把正在跑的导航目标一起取消）。`_seen` 去重集合用有界字典（默认 1000 条）防止长跑演示无限增长。
- **巡检跳过语义**：`skip_failed_waypoints:=true` 时，巡检航点重试耗尽后记 `skipped` 并继续本轮（`med_remind / return_home` 永不跳过，其路线是提醒流程的必要路径）；`PatrolTracker` 记每航点 `success/fail/skip` 统计，报告带 `outcome=completed｜completed_with_skips｜failed`、`skipped`、`stats`。
- `task_manager_node` 的 Nav2 胶水：`_try_send_goal()` 只在 `server_is_ready()` 时发；目标被拒/中止 → `_nav_fail_or_retry()` 按 `nav_retry_backoff_s`（默认 2.0 s）退避重试，最多 `nav_max_retries`（默认 3）次，仍失败才把任务置 `failed`；`nav_timeout_s`（60 s）只覆盖「等待 server 就绪 + 单次 goal」窗口。若超时时有在途 goal（`pending`），重试前先 `cancel_goal_async()` 并作废旧回调代次。
- 所有节点用 ROS 时钟（`get_clock()`，`use_sim_time:=true` 即仿真时间）作为超时/事件时间戳的唯一时间基；纯 Python 模块不依赖时钟，时间由调用方传入。

### 4.2 健康告警（`core/health.py`，参数 `config/health_rules.yaml`）

```
normal ──连续3次异常且持续≥5s──► pending_confirm ──15s 未确认──► escalated
   ▲                                 │ ack                          │ ack
   │                                 ▼                              ▼
   └──── 连续3次正常 ──── acknowledged / resolved ◄─────────────── escalated
任意状态：单样本触及紧急阈值（HR>130 或 <40 或 SpO2<90）→ 立即 escalated
```

- 阈值：`hr_high 110 / hr_low 50 / spo2_low 93`（轻微）；`hr_emergency_high 130 / hr_emergency_low 40 / spo2_emergency_low 90`（紧急）。
- 合法范围过滤：HR 25–220、SpO2 50–100，越界样本丢弃（`invalid_data` 事件带节流）；离线帧/无效帧会清零异常连续计数（不把断档算成"连续异常"）。
- 恢复：连续 3 次正常才回 `normal`（避免抖动）。
- **确认 ≠ 已恢复**：`acknowledged` 之后若异常样本仍在（持续 `renotify_after_ack_s`，默认 60 s）→ 再次 `escalated`。
- **紧急告警只能由护理端签收**（`source=caregiver`）；老人点"我没事"（`source=elder`）对 emergency 无效（核心层直接拒绝，看板也不显示该按钮）。
- 告警 `escalated` 只是给陪护端的通知（看板 + 事件 + 日志），**不派机器人前往**。
- **设备告警**（`kind=device`）：手环连续离线 `offline_escalate_s`（默认 300 s）且当前没有体征告警 → 升成设备告警（`level=warning`、`state=escalated`），提示"当前无法监测体征"；设备告警同样**只能护理端签收**（老人说"我没事"不成立）。手环电量 `< battery_low_pct`（默认 20%）发一次节流的 `device_low_battery` 事件，回到阈值 +5% 才重新布防（回差）。
- **个体化阈值**：`config/elders.yaml` 里老人可带 `health_overrides`（扁平 `HealthConfig` 字段名，如李爷爷卧床 `hr_high: 115 / hr_low: 48`）；覆盖值按同一套规则校验，紧急阈值与合法范围不可被覆盖成自相矛盾。
- **告警历史**：`HealthMonitor.alert_history()` 保留最近 200 条 `HealthAlert`（含已解除）；看板另存最近 50 条状态变化（`alert_history`），便于回看"谁在什么时候被解除"。

### 4.3 服药提醒（`core/medication.py`）

```
idle ──trigger──► scheduled ──任务 done──► reminding ──ack_timeout_s 超时──► escalated
                     │                        │ ack                             │ ack
                     └─任务 failed/cancelled──► failed（转人工）                 ▼
                                                                           confirmed
```

- `reminding/escalated` 的 `ack` 都算确认（可按 `task_id` 精确匹配）；`ack_timeout_s` 由 launch 参数传（默认 15 s，冒烟脚本用 3 s）。
- **单活跃提醒**：`MedicationFlow.has_unfinished()` 为真时（已有 `scheduled/reminding/escalated` 的提醒），再触发新提醒会被明确拒绝（`med_busy` 事件 + 提示"请先处理"），**不会**把未确认的提醒静默覆盖；核心层 `start()` 此时抛 `RuntimeError`。
- **防重复给药（冷却）**：某位老人刚确认服药后 `cooldown_s`（节点参数 `med_cooldown_s`，默认 300 s）内再次触发该老人的提醒会被拒绝（`med_cooldown` 事件，提示剩余秒数）；冷却按老人分开计算，不影响另一位老人。
- 送药任务失败/取消：`MedicationFlow.fail()` 置 `failed` 并记录历史；`failed` 的提醒事后补 ack **不会**被翻成 `confirmed`（不伪报送达）。
- **依从性统计**：`MedicationFlow.adherence_stats()`（可选按老人）给出 `confirmed / escalated / failed / total / adherence_rate`，分母是「已判定」的三类状态，`scheduled/reminding` 等未定状态不计入；看板 `med_adherence` 用同一口径汇总每个 `task_id` 的最终状态。
- 这是有意的单槽设计：同一时刻只提醒一位老人；看板/接口层面提示忙，不给"静默覆盖"的错觉。

## 5. 控制台 API（`core/dashboard_server.py`）

| 方法 | 路径 | 请求体 | 作用 |
|---|---|---|---|
| GET | `/` | — | 单页控制台 |
| GET | `/api/state` | — | 聚合状态：elders / alerts / alert_history / task / task_history / med / med_history / med_adherence / patrol / events / vision |
| POST | `/api/sim/band` | `{elder_id, mode}` | 设置手环模拟模式 |
| POST | `/api/health/ack` | `{elder_id, source}` | 确认健康告警 |
| POST | `/api/med/trigger` | `{elder_id, med_name, slot_color}` | 触发服药提醒 |
| POST | `/api/med/ack` | `{elder_id, task_id?}` | 确认服药（带 `task_id` 时精确匹配当前提醒） |
| POST | `/api/task` | `{action: start_patrol｜return_home｜cancel｜reset, task_id?}` | 任务指令（`cancel` 带 `task_id` 只取消那一条；取消排队/挂起任务不会打断当前导航） |
| POST | `/api/reset` | — | 清空告警 / 任务 / 服药 / 巡检状态 |

## 6. 仿真与 Nav2

- **世界**：`tools/layout.py` 是唯一真源（外墙 12.4 m × 10.8 m、墙高 2.4 m、墙厚 0.15 m、4 个门洞/开口、5 块地板、分药柜台、服务台、充电桩、茶几、平行杠、4 个药盒）。`build_world.py` 由此生成 SDF：13 个 `<include>` = `sun` + 12 个命名实体（1 位卧床老人 `TrolleyBedPatient`、1 个自制轮椅老人 `nursing_elder_wheelchair`（视觉用 Fuel `PatientWheelChair` 网格、碰撞体 1.12×0.64×1.30 m）、床头柜、4 个金属柜、康复桌、器械车、2 位访客、血压车）；地面是自定义的 `ground` box 模型，不是 `ground_plane`。
- **地图**：`generate_map.py` 从同一布局导出 `maps/nursing_map.pgm`（260×228，0.05 m/px，origin [-6.5, -5.7]）。
- **Nav2**：`config/nav2_params.yaml` 基于 Humble `nav2_bringup` 默认参数改写：AMCL `set_initial_pose: True`、初始位姿 (4.6, −4.2, yaw 90°)=home；`max_vel_x = max_speed_xy = 0.22`（速度平滑器同限）、`robot_radius 0.22`、膨胀 0.55、`xy_goal_tolerance 0.20`、`yaw_goal_tolerance 0.30`、`movement_time_allowance 15.0`、`vtheta_samples 40`；局部代价地图只保留 `obstacle_layer`（原先的 `voxel_layer` 与它重复订阅同一路 `/scan`，已删除）；`current_goal_checker / current_progress_checker` 显式指定。
- **Gazebo 插件事实**：ROS 2 Humble 的 `libgazebo_ros_init.so` / `libgazebo_ros_factory.so` 是 **SystemPlugin**，写进 `.world` 会报 `incorrect plugin type`，因此由 `gzserver <world> --verbose -s libgazebo_ros_init.so -s libgazebo_ros_factory.so` 传入；`libgazebo_ros_state.so` 是 WorldPlugin，留在 world 文件内。
- **启动顺序（`full_demo.launch.py`）**：`gazebo_world.launch.py`（gzserver + robot_state_publisher + spawn_entity）→ `navigation.launch.py`（包装 `nav2_bringup/launch/bringup_launch.py`：map=`maps/nursing_map.yaml`、params=`config/nav2_params.yaml`、use_sim_time=true、autostart=true、use_composition=False）→ `core_stack.launch.py`（`nav_mode:=nav2, use_sim_time:=true`）。
  Nav2 节点在机器人 spawn 之前就已启动，头几秒会打印 `Timed out waiting for transform ... odom`，TF 到达后自动恢复，属正常现象；`task_manager` 的退避重试保证在 Nav2 尚未完全 active 时不会把任务判死。
- **模型搜索路径**：`GAZEBO_MODEL_PATH` 需包含 `nursing_care_gazebo/models`、`turtlebot3_gazebo/models`（Waffle 的视觉网格 `model://turtlebot3_common/...`）、`~/.gazebo/models`、`/usr/share/gazebo-11/models`。
