# Round 1 独立代码审查报告（只读）

- 审查对象：`Elderly-Rehabilitation` 仓库（本地快照）
- 审查时间：2027-01-01
- 审查方式：只读静态阅读 + 纯 Python 单测 + 只读脚本复现（未修改任何源码，未启动 Gazebo/Nav2）
- 单测执行：`cd nursing_care_ws/src/nursing_care && source /opt/ros/humble/setup.bash && export PATH=/usr/bin:$PATH && PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 PYTHONPATH=$PWD:/opt/ros/humble/lib/python3.10/site-packages:$PYTHONPATH /usr/bin/python3 -m pytest test -q` → **43 passed in 0.79s**
- 只读复现：`tools/check_geometry.py` 退出码 0；`tools/generate_map.py` 生成的网格与仓库内 `nursing_map.pgm` 字节一致；`tools/build_world.py --stdout` 与 `nursing_home.world` 去掉末尾换行后一致。
- 结论：**未发现 P0**。发现 P1 共 7 项，P2 共 15 项。核心三幕（巡检 / 吃药提醒—确认—升级 / 健康告警降噪—确认—升级）的主路径可运行，且已有冒烟与全链路证据；主要风险集中在多老人并发状态、告警确认语义、调度优先级、Nav2 超时重试、仿真时间/墙钟混用，以及若干需求覆盖与文档/测试盲区。

> 说明：审查期间仓库文档仍在并发生成，文档相关结论以本次审查时磁盘上能看到的内容为准。

---

## P0（必须立即修复）

**无。** 未发现会导致主链路必然崩溃或数据不可恢复的 P0 缺陷；但 P1-01/P1-02/P1-04/P1-05 属于演示扩展场景或多老人并发时会暴露的安全性/逻辑问题，建议在交付前修复。

---

## P1（建议交付前修复）

### P1-01 多老人告警时任务暂停/恢复只用一个布尔量，第二起告警会被忽略或提前恢复
- 文件:行：`nursing_care_ws/src/nursing_care/nursing_care/nodes/task_manager_node.py:95`、`:354-369`
- 证据：`self._alert_paused` 是单个 bool。老人 A 进入 `pending_confirm` 时置 True 并停任务；老人 B 随后也进入 `pending_confirm` 时因 `if not self._alert_paused` 直接跳过；老人 A 一旦 `acknowledged/resolved`，无条件把 `_alert_paused=False` 并 `resume_after_alert()`，此时老人 B 的告警仍然有效，机器人却恢复巡检/送药。
- 建议修法：维护 `active_alerts: dict[elder_id, alert_state]`（或 set），只在集合为空时恢复；`acknowledged/resolved` 按 `elder_id` 移除，新增/升级单独记录；补充“双老人先后告警”单测。

### P1-02 健康告警确认后持续异常（尤其 emergency）不会再次告警，且“老人确认我没事”可确认紧急告警并恢复机器人
- 文件:行：`nursing_care_ws/src/nursing_care/nursing_care/core/health.py:239-281`、`:332-349`；`nursing_care_ws/src/nursing_care/nursing_care/web/dashboard.html:146-147`；`nursing_care_ws/src/nursing_care/nursing_care/nodes/task_manager_node.py:363-369`；测试 `test/test_health.py:69-70`
- 证据（已用纯 Python 复现）：
  - `t=0` 紧急样本 `HR=136/SpO2=88` → `alert_escalated`；`acknowledge(source='elder')` → `acknowledged`；`t=2`、`t=3` 仍为紧急值 → `on_sample` 返回 `[]`，状态一直是 `acknowledged`。原因：`health.py:241` 仅当 `alert.level != EMERGENCY` 才升级；此后既不重新告警也不再升级，`tick()` 只处理 `pending_confirm`。
  - 看板对所有告警（包括 `level=emergency`）都渲染“老人确认：我没事”按钮（`dashboard.html:146`），`acknowledge()` 不校验 `source` 与级别（`health.py:332-349`）；`task_manager_node.py:363-369` 收到 `acknowledged` 立即恢复机器人任务。
  - 类似地，老人对 warning 点“我没事”后，只要异常持续（未达紧急阈值），机器人恢复且护理端不再收到任何提醒（`tick(100)` 也无事件）。
- 建议修法：区分 `source`：emergency 只允许 caregiver/医护确认，elder 确认不得关闭紧急告警；告警已 `acknowledged` 但读数仍异常时，累计 N 帧后重新升级或保持暂停；看板按级别隐藏老人确认按钮；补充“紧急→确认→持续紧急”“warning 持续异常”测试。

### P1-03 调度器恢复时 suspended 永远先于 queued，造成优先级反转（处方提醒可被巡检挡住）
- 文件:行：`nursing_care_ws/src/nursing_care/nursing_care/core/scheduler.py:57-58`、`:143-157`；测试 `test/test_scheduler.py:36-45`
- 证据（已用纯 Python 复现）：提交 `patrol(p)` → 运行；提交 `med_remind(m1)` → 抢占 p；再提交 `med_remind(m2)` → `queue:m2`；`complete('m1')` 返回 `["done:m1", "resume:p"]`，恢复的是 suspended 的 patrol，而不是 queued 的 med_remind。暂停告警时同样：`pause_for_alert()` 后提交新 med，`resume_after_alert()` 返回 `resume:p`。原因：`_start_next()` 先无条件消费 `suspended`，再消费 `queue`，未跨两个容器按 `(priority, seq)` 比较。现有单测 `test_scheduler.py:43-45` 还把该行为写死为期望值。
- 建议修法：`_start_next()` 在 `suspended + queue` 合并集合中选 `(priority, seq)` 最小者；同优先级任务仍保持 FIFO；修正对应单测并增加“suspended 低优先级 + queue 高优先级”用例。

### P1-04 服药提醒全局只保留一个 active，第二次触发会把尚未确认的提醒移入 history 并静默丢弃
- 文件:行：`nursing_care_ws/src/nursing_care/nursing_care/core/medication.py:32-36`、`:39-61`、`:108-111`；`nursing_care_ws/src/nursing_care/nursing_care/nodes/med_reminder_node.py:88-90`、`:120-134`；测试 `test/test_medication.py:41-46`
- 证据（已用纯 Python 复现）：`m1` 已 `reminding`，再 `start('m2', 'elder_wang', ...)` → `active=m2`，`m1` 进入 `history` 且状态停在 `reminding`；之后 `tick(100)` 只检查 `m2`（`scheduled`）返回 `None`，`m1` 永远不会超时升级。节点层同步：第二次 `med_command` 直接调用 `flow.start()`，而 `task_manager` 里 `m1` 仍会按序执行，但 `med_reminder._on_task_state` 只认 `active.task_id`（`med_reminder_node.py:125`），因此 `m1` 到达床边后不会进入 `reminding`，也不会提醒/升级。`test_new_task_archives_previous` 把“覆盖旧任务”写成了期望行为。
- 建议修法：`MedicationFlow` 改为按 `task_id`/`elder_id` 管理多个任务（至少 active 列表 + 每任务 deadline），或节点层在有未确认任务时拒绝/排队新的触发并给出明确提示；绝不能在未确认时把任务静默归档；补充双老人连续触发的单测。

### P1-05 Nav2 单次 goal 超时重试未取消旧 goal，旧目标仍可能在 Nav2 侧执行，且被新代次回调忽略
- 文件:行：`nursing_care_ws/src/nursing_care/nursing_care/nodes/task_manager_node.py:279-289`、`:400-419`、`:427-446`、`:463-475`
- 证据：`_nav_state == "pending"` 且 `_nav_deadline` 到期时，`_tick()` 调 `_nav_fail_or_retry(now)`；该函数只重置 `_nav_state="waiting"`、`_nav_retry_at`、`_nav_deadline`，没有调用 `self._nav_goal_handle.cancel_goal_async()`。退避结束后 `_try_send_goal()` 重新 `_send_nav_goal()`，`_nav_gen += 1`，旧 goal 的 `_nav_result_cb` 因 `gen != self._nav_gen` 被直接丢弃（`:464-465`），但 Nav2 服务端可能仍在执行旧目标或排队。`_nav_goal_handle` 也已被新 handle 覆盖，旧 goal 失去取消入口。
- 建议修法：超时重试前显式 `cancel_goal_async()` 并等待 cancel 结果（或至少把旧 handle 记入待取消列表），且在收到旧 goal 终态后再发新 goal；为新旧 goal 加日志与测试（可用 mock ActionClient）。

### P1-06 仿真时间（`use_sim_time`）与墙钟混用：超时、事件时间戳、数据库时间不可比；暂停 Gazebo 时仍会超时
- 文件:行：
  - `nursing_care_ws/src/nursing_care/nursing_care/nodes/task_manager_node.py:262`、`:269`、`:275`、`:296`、`:327`（全部用 `time.time()` 计算 `sim_wait`/`nav_deadline`/`_nav_retry_at`/进度时间）
  - `nursing_care_ws/src/nursing_care/nursing_care/nodes/med_reminder_node.py:87`、`:112`、`:128`、`:153`、`:186`（ack 超时、任务时间、事件 ts 全部墙钟）
  - `nursing_care_ws/src/nursing_care/nursing_care/nodes/health_monitor_node.py:147-151`、`:166-171`、`:184`（timer 用 ROS 时钟，事件 ts 用样本 stamp/ROS 时钟，ack 无 now 时用墙钟）
  - `nursing_care_ws/src/nursing_care/nursing_care/nodes/dashboard_node.py:95`、`:103`、`:123`、`:145`（聚合时间用墙钟）
  - `nursing_care_ws/src/nursing_care/launch/core_stack.launch.py:44-45` 与 `nursing_care_ws/src/nursing_care_gazebo/launch/full_demo.launch.py:52`
- 证据：`full_demo.launch.py` 以 `use_sim_time:=true` 启动全部节点。health 的 `confirm_timeout_s` 由 ROS 时钟驱动（仿真暂停时暂停计时），而 med 的 `ack_timeout_s` 与 task 的 `nav_timeout_s` 由 `time.time()` 驱动（仿真暂停或 RTF<1 时仍按墙钟计时/超时/重试）；`health_monitor` 发到 `/nursing/event` 的 `ts` 是样本 stamp（仿真时间，从 0 起），而 `med_reminder`/`task_manager`/`dashboard` 的 `ts` 是 Unix 墙钟，`storage` 里 `vitals` 与 `med_logs`/`patrol_logs` 同样混用两套时间。看板 `new Date(ts*1000)` 会把仿真时间事件显示为 1970 年时间。
- 建议修法：为每个节点统一使用 `self.get_clock().now().nanoseconds/1e9` 作为计时与事件戳（或统一墙钟并显式文档化）；`HealthMonitorNode._on_ack` 传入 ROS 时钟 now；`use_sim_time` 时禁止裸用 `time.time()`；补一条 `use_sim_time=true` 的单元/集成测试。

### P1-07 需求覆盖缺口：原 12-27 场景 2、BLE 加密、药盒颜色识别未落地（README 只披露了其中一部分）
- 文件:行：`README.md:5`、`:119-121`；`nursing_care_ws/src/nursing_care/config/waypoints.yaml`（仅巡检/服药路线，无 escort 路线）；`nursing_care_ws/src/nursing_care/nursing_care/topics.py:17`；`nursing_care_ws/src/nursing_care/nursing_care/core/vision.py:1-65`；`nursing_care_ws/src/nursing_care/nursing_care/nodes/band_sim_node.py:113-120`；`nursing_care_ws/src/nursing_care/nursing_care/nodes/task_manager_node.py:4-8`
- 证据：
  - 12-27 口径中的“行动不便老人收到医生信息后，机器人定位并带往康复中心”没有对应任务类型/流程；`task_manager` 只有 `patrol / med_remind / return_home`，`rehab_end` 只是巡检航点，没有 escort/locate 任务。
  - BLE 手环为明文 `BandData.device_id + heart_rate/spo2`，无加密、签名或防重放；任何能发布 `/nursing/band` 的节点都可以伪造任意老人生命体征并触发/解除告警。
  - 药盒颜色识别只有 `core/vision.py` 的纯函数和 `TOPIC_VISION_MEDBOX` 常量，没有 ROS 节点调用 `verify_slot`/`majority_color`，`slot_color` 由调用方手填；`vision_node` 只做 Haar 人脸计数，且机器人是 stock TurtleBot3 Waffle（低前置摄像头），没有“头顶摄像头+抬高的上半身/机械臂”模型。
  - 审查任务给定的“三幕”口径（巡检/服药/健康）本身已实现，应急未派机器人前往、未采集人脸特征也满足；以上是相对原项目背景的缺口，其中“无机械臂”README 已明确列为限制，但“场景 2 缺失、BLE 无加密、颜色识别未接入”未在 README 已知限制中说明。
- 建议修法：向用户确认交付范围是否只按“三幕”验收；若按原项目验收，至少补 `escort` 任务类型与 `elder_wang` 路线、颜色校验节点/工作流接入、手环消息签名/认证占位；并在 README 已知限制逐条披露未覆盖项。

---

## P2（建议修复/记录）

### P2-01 离线/无效帧不清空异常连续计数，恢复在线后的异常可能提前达到阈值；离线本身也不触发健康告警
- 文件:行：`nursing_care_ws/src/nursing_care/nursing_care/core/health.py:183-229`、`:283-302`
- 证据：`on_sample` 在 `online=False` 或 `_valid=False` 时直接 `return`，未清 `bad_streak/bad_since`。若异常 1 帧后离线 10 秒再恢复异常，`bad_streak` 会从旧值继续累加，`duration = ts - bad_since` 跨过离线空档，可能只需更少连续有效异常帧就触发告警；同时离线只产生 `device_offline` 事件，不产生 `HealthAlert`，看板老人卡 `health_state` 仍为 `normal`。
- 建议：离线或复位时清空 `bad_streak/bad_since`（或明确把“有效样本连续”定义写进文档并测试）；评估离线超 N 秒是否应升级为设备告警。

### P2-02 健康节点写生命体征未捕获 SQLite 异常，且三个节点独立连接同一 DB 文件
- 文件:行：`nursing_care_ws/src/nursing_care/nursing_care/nodes/health_monitor_node.py:104-115`；`nursing_care_ws/src/nursing_care/nursing_care/core/storage.py:60-70`；`nursing_care_ws/src/nursing_care/nursing_care/nodes/med_reminder_node.py:172-177`；`nursing_care_ws/src/nursing_care/nursing_care/nodes/task_manager_node.py:302-306`、`:503-508`
- 证据：`health_monitor_node._on_band` 直接调用 `self.storage.record_vital(...)`，未像 `_emit`（`:159-163`）那样 `try/except`；`Storage` 每次写入立即 `commit()`，SQLite 锁冲突/磁盘错误抛异常会从订阅回调冒出。health/med/task 三个进程各自 `Storage(db_path)` 连接同一个 `~/.ros/nursing_care/nursing.db`，只有 `timeout=15.0` 而没有单写者或重试封装。
- 建议：所有写库点统一 try/except + 限频日志；考虑单写者节点或重试/队列；补并发写入测试。

### P2-03 服药确认只按 `elder_id` 匹配，没有 `task_id`；失败分支绕过状态机
- 文件:行：`nursing_care_ws/src/nursing_care/nursing_care/core/medication.py:78-93`；`nursing_care_ws/src/nursing_care/nursing_care/nodes/med_reminder_node.py:104-118`、`:135-141`
- 证据：`acknowledge(elder_id, now, source)` 不接收 `task_id`，同一老人连续两次提醒时，旧提醒的迟到确认可能确认新提醒；`_on_task_state` 的 `failed/cancelled` 分支直接改 `active.state/message`，不经过 `MedicationFlow`、不写 history，和 `tick/acknowledge` 路径不一致。
- 建议：`med_ack` 携带 `task_id` 并校验；失败/取消在 `MedicationFlow` 增加正式方法并记录 history。

### P2-04 复位路径不一致：`/api/task reset` 只重置任务管理器；`/api/reset` 的 med idle 消息与 reset 事件存在竞态
- 文件:行：`nursing_care_ws/src/nursing_care/nursing_care/nodes/task_manager_node.py:158-159`、`:371-381`；`nursing_care_ws/src/nursing_care/nursing_care/nodes/dashboard_node.py:137-142`、`:187-197`；`nursing_care_ws/src/nursing_care/nursing_care/nodes/med_reminder_node.py:143-150`；`nursing_care_ws/src/nursing_care/nursing_care/core/dashboard_state.py:72-78`；`tools/smoke_core_ros.py:160-161`
- 证据：
  - `/api/task {"action":"reset"}` 发布到 `/nursing/task_command`，只触发 `task_manager._reset()`，不会复位 health/med/dashboard；且 `task_manager._reset()` 不发布任何 task/event，看板仍显示旧任务/旧告警，若此时有 `scheduled` 服药任务，`med_reminder` 会永远停在 `scheduled`。
  - `/api/reset` 由 dashboard 发布 `/nursing/sim/reset` 后立即 `clear_on_reset()`；`med_reminder` 随后发布 `MedicationTask(state="idle")`，`health_monitor` 随后发布 `reset` 事件。两条 DDS 消息来自不同发布者，顺序无保证：若 `idle` 晚于 `reset` 事件到达，`_on_med` 会把 `_med` 重新写成非 None 的 idle 字典，导致冒烟谓词 `s.get("med") is None`（`smoke_core_ros.py:161`）偶发失败，尽管证据中曾通过。
- 建议：统一复位入口（`/api/task reset` 映射为全栈 reset 或移除）；`DashboardState` 对 `state=="idle"` 的 med 消息存为 None；reset 完成由明确的 ack/顺序保证，避免竞态。

### P2-05 送药进度复用了 `/nursing/patrol_progress`，看板“巡检”卡片显示送药航点且进度条异常
- 文件:行：`nursing_care_ws/src/nursing_care/nursing_care/nodes/task_manager_node.py:307-317`；`nursing_care_ws/src/nursing_care/nursing_care/nodes/dashboard_node.py:127-130`；`nursing_care_ws/src/nursing_care/nursing_care/web/dashboard.html:200-215`
- 证据：`_on_arrive()` 对非 patrol 任务也向 `TOPIC_PATROL_PROGRESS` 发布 `{"task_id", "kind","waypoint","timestamp"}`（无 `index/total`）；dashboard 不区分 kind 直接 `update_patrol_progress`，前端 `pr.total` 为空 → 进度 0%，显示 `waypoint (undefined/undefined)`。
- 建议：为非巡检任务使用独立 topic 或在 dashboard 侧按 `kind` 过滤；`renderPatrol` 对缺字段做防御。

### P2-06 任务 ID 生成可能碰撞；重复 `task_id` 会先覆盖 `_tasks` 再被调度器静默丢弃
- 文件:行：`nursing_care_ws/src/nursing_care/nursing_care/nodes/task_manager_node.py:189-197`；`nursing_care_ws/src/nursing_care/nursing_care/core/scheduler.py:70-73`；`nursing_care_ws/src/nursing_care/nursing_care/nodes/med_reminder_node.py:84-86`
- 证据：`f"{prefix}_{int(time.time()*1000) % 100000000}"` 模 1e8 每约 27.8 小时回绕，碰撞时 `scheduler.submit` 返回 `[]`（静默丢弃），但 `_submit` 已执行 `self._tasks[task.task_id] = task`，覆盖旧任务对象；之后旧任务的事件会查到新对象。med_reminder 生成的 `task_id` 同样基于余数，且不检查 scheduler 是否接受。
- 建议：使用 `uuid4().hex` 或递增计数器 + 进程 ID；重复 ID 显式报错/拒绝；`_submit` 先确认被接受再登记对象。

### P2-07 `load_waypoints` 不校验 `return_home` 依赖的 `home` 航点，缺失时在定时器回调里 KeyError
- 文件:行：`nursing_care_ws/src/nursing_care/nursing_care/core/config.py:72-88`；`nursing_care_ws/src/nursing_care/nursing_care/nodes/task_manager_node.py:145-153`、`:259-260`
- 证据：`load_waypoints` 只校验 `patrol_route` 与 `med_routes` 引用的航点；`return_home` 硬编码 `["home"]`，`_goto_next_waypoint()` 直接 `self.waypoints[name]`；若配置删掉/改名 `home`，任务启动即抛 `KeyError`。当前 `waypoints.yaml` 有 `home`，属健壮性缺口。
- 建议：配置加载时校验 `home` 存在；或 `return_home` 路由也走统一的未知航点拒绝逻辑（`_publish_event("task_rejected", ...)`）。

### P2-08 看板 HTTP 接口无鉴权、默认监听 `0.0.0.0`，且解析 `Content-Length` 未保护、所有命令无校验统一回 `ok:true`
- 文件:行：`nursing_care_ws/src/nursing_care/nursing_care/core/dashboard_server.py:19-25`、`:74-93`；`nursing_care_ws/src/nursing_care/nursing_care/nodes/dashboard_node.py:38`、`:148-198`
- 证据：`DashboardHTTPServer` 默认 `host="0.0.0.0"`，无 token/来源校验；任何能访问 5000 端口的客户端都能调用 `/api/med/trigger`、`/api/health/ack`、`/api/reset`、`/api/sim/band`。`do_POST` 中 `int(self.headers.get("Content-Length", "0") or 0)` 在 `try` 之外，非法头会直接抛异常且无响应；请求体无上限；`_handle_command` 对未知 elder/mode 也返回 `{"ok": True}`，调用方无法发现指令被节点丢弃（`band_sim_node.py:71-80`、`med_reminder_node.py:78-81` 仅日志）。
- 建议：默认绑定 `127.0.0.1` 或加简单 token；限制 body 大小并捕获非法 `Content-Length`；命令 handler 做参数校验并返回明确错误。

### P2-09 看板事件时间线重复记录健康告警事件
- 文件:行：`nursing_care_ws/src/nursing_care/nursing_care/nodes/dashboard_node.py:98-106`；`nursing_care_ws/src/nursing_care/nursing_care/nodes/health_monitor_node.py:157-158`、`:165-180`
- 证据：`health_monitor` 每次状态变化既发布 `/nursing/event`（经 `_on_event` 进 `state.events`），又发布 `HealthAlert`；`dashboard_node._on_alert` 又额外 `add_event({"kind": f"health_{msg.state}", ...})`，同一状态变化在时间线出现两条（`alert_created` + `health_pending_confirm`）。
- 建议：只保留一条来源（推荐 `/nursing/event`），或在 `_on_alert` 侧不追加事件。

### P2-10 可选视觉节点：忽略 `msg.step`、QoS 未对齐、缺依赖声明；颜色识别常量/函数是死代码
- 文件:行：`nursing_care_ws/src/nursing_care/nursing_care/nodes/vision_node.py:40`、`:53`、`:63-72`；`nursing_care_ws/src/nursing_care/nursing_care/topics.py:17`；`nursing_care_ws/src/nursing_care/nursing_care/core/vision.py:40-65`；`nursing_care_ws/src/nursing_care/package.xml:15-22`；`nursing_care_ws/src/nursing_care/launch/core_stack.launch.py:112-122`
- 证据：`np.frombuffer(...).reshape((msg.height, msg.width, 3))` 未使用 `msg.step`，带行填充的图像会 reshape 失败（异常被捕获仅告警）；订阅 `Image` 使用默认 QoS（depth 2，reliable），而 Gazebo 传感器常用 `SensorDataQoS`（best effort），存在 QoS 不兼容风险（未实机验证，需核对）；`package.xml` 未声明 `python3-opencv`/`python3-numpy`，无 OpenCV 时节点只告警不退出；`TOPIC_VISION_MEDBOX` 与 `verify_slot/majority_color` 无任何节点引用。实际相机话题 `/camera/image_raw` 已由 Gazebo Waffle 插件提供（见 `docs/evidence/gazebo_world_smoke_topics.txt`）。
- 建议：按 `msg.step` 切片或改用 `cv_bridge`；确认并显式设置 `qos_profile_sensor_data`；补充可选依赖说明；要么接入药盒颜色节点，要么删除/标注未用的 `TOPIC_VISION_MEDBOX` 与相关说明。

### P2-11 包依赖声明不完整，干净环境/rosdep 可复现性不足
- 文件:行：`nursing_care_ws/src/nursing_care_interfaces/CMakeLists.txt:8-17`、`nursing_care_ws/src/nursing_care_interfaces/package.xml:10-13`；`nursing_care_ws/src/nursing_care/package.xml:15-22`；`nursing_care_ws/src/nursing_care_gazebo/package.xml:13-23`
- 证据：`nursing_care_interfaces/CMakeLists.txt` `find_package(std_msgs REQUIRED)` 且 `DEPENDENCIES std_msgs`，但 `package.xml` 没有 `<depend>std_msgs</depend>`，rosdep 不会安装、colcon 拓扑排序不保证顺序；`nursing_care/package.xml` 未声明 `launch`/`launch_ros`/`ament_index_python`（launch 文件直接 import）及可选 `python3-opencv`；`nursing_care_gazebo/package.xml` 未声明 `launch`/`launch_ros`/`ament_index_python`（三个 launch 文件使用）。当前机器已装 ROS 桌面依赖所以 `colcon build` 通过（证据 `docs/evidence/colcon_build_summary.txt`）。
- 建议：补齐 `<exec_depend>`/`<depend>` 清单，并在一台未预装 nav2/gazebo 的干净环境验证 `rosdep install` + `colcon build`。

### P2-12 文档与代码不一致及文档索引缺失（截至审查时）
- 文件:行：`docs/architecture.md:8`、`:18`、`:42`、`:94`；`docs/metrics.md:46`；`README.md:45`、`:114`、`:119`；`nursing_care_ws/src/nursing_care/nursing_care/core/vision.py:1-5`；`nursing_care_ws/src/nursing_care/nursing_care/nodes/band_sim_node.py:32`；`nursing_care_ws/src/nursing_care/nursing_care/nodes/vision_node.py:40`；`nursing_care_ws/src/nursing_care/nursing_care/nodes/dashboard_node.py:60`
- 证据：
  - `docs/architecture.md:18` 写 band_sim 支持 `noisy` 模式；实际 `_VALID_MODES = {"normal","mild","emergency","offline"}`（`band_sim_node.py:32`），HTML 也没有 noisy 按钮。
  - `docs/architecture.md:42` 写 `/nursing/vision/face_count` 为 `String` JSON；实际发布/订阅类型均为 `std_msgs/Int32`（`vision_node.py:40`、`dashboard_node.py:60`）。
  - `docs/architecture.md:8` 写 core `vision` 是“人脸计数”；实际 `core/vision.py` 是药盒 HSV 颜色分类，人脸计数在 `vision_node.py`。
  - `docs/architecture.md:94` 与 `docs/metrics.md:46` 写 world include 了 `ground_plane`；实际 world 是自定义 `ground` 模型 + `sun` include（`nursing_home.world:5-7,42-54`），13 个 include = sun + 12 个命名模型。
  - `README.md:45` 列了 `CHANGELOG.md`，审查时该文件不存在；`README.md:114` 索引的 `docs/iterations.md` 审查时不存在（`docs/reviews/` 当时为空）；`README.md:119` 在交付文档中出现内部对话里的非正式称呼，建议改为中性表述。
- 建议：逐条按代码修正文档；补齐或删除索引链接；README 避免内部人称；文档变更纳入提交。

### P2-13 测试盲区：缺节点/ROS/Nav2/并发/边界测试，干跑脚本有硬编码断言
- 文件:行：`nursing_care_ws/src/nursing_care/test/` 全部 10 个文件；`nursing_care_ws/src/nursing_care/nursing_care/sim/dry_run_demo.py:102`；`test/test_health.py:69-70`；`test/test_scheduler.py:36-45`；`test/test_medication.py:41-46`；`tools/smoke_core_ros.py:111`、`:175`
- 证据：
  - `dry_run_demo.py:102` `checks["noisy_single_sample_ignored"] = True` 是恒真硬编码，并未实际断言“单帧异常被降噪过滤”（虽然 `test_health.py:33` 覆盖了单次 mild 后正常）。
  - `test_health.py:69-70` 把“ack 后继续异常不再告警”写成期望；`test_scheduler.py:43-45` 把 suspended 优先于高优先级 queued 写成期望；`test_medication.py:41-46` 把覆盖未确认任务写成期望——这三条恰好固化了 P1-02/P1-03/P1-04。
  - 43 条全是纯 Python；没有节点类单测（health_monitor/med_reminder/task_manager/dashboard_node）、没有 Nav2 mock 测试、没有 `use_sim_time` 测试、没有多老人并发、没有 HTTP 异常输入、没有阈值边界（恰等于 110/130/93/90/25/220）与 NaN/Inf 测试；`storage` 只测单线程单连接。
  - `smoke_core_ros.py:111` `wait_for(lambda s: s.get("task") is None, 10)` 必然超时 10 秒（任务完成后 `DashboardState._task` 保留 done 字典，直到 reset 才清），返回值被丢弃；冒烟未验证告警时任务确实暂停/恢复、未验证 emergency 时机器人未前往、未验证多老人同时告警、未验证 med 失败分支。
- 建议：修正三条固化缺陷的单测；为干跑去掉硬编码断言；给 `task_manager`/`med_reminder` 抽出可注入 clock/nav 的可测方法；保留冒烟但增加上述场景 + 断言机器人位置/任务状态；增加边界与异常输入测试。

### P2-14 几何检查器盲区：漏掉 home→首航点/取药首段，A* 允许斜穿墙角，净空阈值与 Nav2 不一致
- 文件:行：`tools/check_geometry.py:79-111`、`:137-154`；`tools/layout.py:20`；`nursing_care_ws/src/nursing_care_gazebo/config/nav2_params.yaml:153`、`:210`、`:215`
- 证据：`check_geometry.py:137-142` 只把 `patrol_route` 相邻点组 leg、`med_routes` 相邻点组 leg；巡检起点 `home` 到 `corridor_east`、取药起点到 `medicine_desk` 不在表中（实际全链路巡检从 home 出发，见 `docs/evidence/full_demo_patrol_ok_log_excerpt.txt`）。A* `ok(r,c)` 只判断目标格净空，允许对角线穿过两个正交方向均为障碍的墙角（未做 corner-cutting 检查）。检查器只用 `ROBOT_RADIUS=0.22`，而 Nav2 `inflation_radius=0.55`、`xy_goal_tolerance=0.20`；`home` 净空仅 0.35 m（充电桩边缘到航点约 0.29 m），属于贴近膨胀区的紧点，值得显式验证而非仅显示 OK。已核对布局模型：床 AABB 2.38×1.02 与 `TrolleyBedPatient.obj` 实际包围盒一致；轮椅视觉网格 `PatientWheelChair.obj` 缩略图显示双脚在脚踏板上、无手机，符合该约束。
- 建议：补齐从 home（及任意任务起点）到首航点的 leg；A* 禁止斜穿障碍角；把 Nav2 膨胀/容差纳入检查或输出告警；为 home 等净空 <0.55 的航点单独标注。

### P2-15 Nav2 启动时序与参数冗余：Nav2 与 spawn 同时启动，局部代价地图双份观测层
- 文件:行：`nursing_care_ws/src/nursing_care_gazebo/launch/full_demo.launch.py:41-57`；`docs/architecture.md:99`；`docs/evidence/full_demo_verify_short.txt`；`nursing_care_ws/src/nursing_care_gazebo/config/nav2_params.yaml:211-245`
- 证据：`full_demo.launch.py` 同时 Include `gazebo_world`、`navigation`、`core_stack`，没有 `TimerAction` 或等待 spawn/Nav2 active；`docs/architecture.md:99` 承认 Nav2 在机器人 spawn 前启动，证据 `full_demo_verify_short.txt` 记录 launch 后 4 s 发起巡检时首个 goal 被拒、靠 task_manager 退避重试成功。这是可恢复的已知时序，但属于不必要的脆弱点。另 `local_costmap` 的 `plugins` 同时启用 `obstacle_layer` 与 `voxel_layer`，两者都订阅 `/scan`；在 2 核/4GB 上重复处理点云/激光增加 CPU，与 `Behavior Tree tick rate 100.00 was exceeded!` 告警可能相关（该因果未实机验证）。
- 建议：用 `TimerAction` 或事件等待 spawn 完成/`/scan` 到位后再启动 Nav2 与 task_manager；局部代价地图只保留一种激光观测层（`obstacle_layer` 或 `voxel_layer`）；保留重试作为兜底。

---

## 已核对通过的点（避免只列问题）

- 三幕主流程单测与冒烟证据齐全：`docs/evidence/smoke_core_output.txt` 12/12；`docs/evidence/full_demo_patrol_ok_log_excerpt.txt` 8/8 航点由 Nav2 到达。
- `tools/generate_map.py` 对应当前 `layout.py` 生成的 `nursing_map.pgm` 与磁盘文件逐字节一致；`build_world.py` 输出去掉末尾换行后与 `nursing_home.world` 一致。
- 门洞宽度、航点净空、A* 可达性当前配置全部通过（`tools/check_geometry.py` 退出码 0，47.03 m）。
- 轮椅老人使用官方 `PatientWheelChair` 视觉网格（`nursing_elder_wheelchair/model.sdf:15-20`），缩略图确认脚在脚踏板、未持手机；卧床老人 `TrolleyBedPatient` 朝向与布局注释一致。
- 隐私边界：`vision_node.py:4-9`、`63-75` 只发布匿名人脸计数 `Int32`，不保存/转发图像；`core/vision.py` 不涉及人脸特征。
- 应急边界：`health.py` / `task_manager_node.py` 未创建任何 `emergency` 前往任务；`TASK_PRIORITY` 中 `emergency` 仅占位，任务管理器收到健康告警只暂停/恢复现有任务。
- `nav2_params.yaml` 中 `bt_navigator.plugin_lib_names` 列出的 47 个插件库在本机 `/opt/ros/humble/lib` 均存在（只读检查无缺失）；Gazebo world 的 12 个命名模型 include 均能在 `models/` 或 turtlebot3 包解析。
- 手环样本时间戳优先取 `header.stamp`（`health_monitor_node.py:92-93`），`_valid` 过滤 25–220 bpm / 50–100% 并丢弃越界值。

---

## 建议修复顺序

1. P1-02（确认语义/紧急告警持续异常）→ P1-01（多老人告警并发）→ P1-04（服药任务被覆盖）→ P1-03（调度优先级反转）→ P1-05（Nav2 超时旧 goal）→ P1-06（时间基准统一）。
2. P2-01、P2-03、P2-04、P2-05、P2-06、P2-07、P2-08、P2-12、P2-13 优先；其余可随迭代清理。
3. 修复 P1-02/P1-03/P1-04 时同步改掉固化旧行为的 3 条单测，否则修复后测试会反向失败。
