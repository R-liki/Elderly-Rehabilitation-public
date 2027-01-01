# 演示脚本（三幕）

> 前提：已完成 `colcon build` 并 `source install/setup.bash`，已跑过 `tools/fetch_models.py`。
> 控制台：`http://localhost:5000`（单页，约 1 秒轮询一次 `/api/state`）。

## 0. 启动

```bash
# 终端 A：一键全仿真（Gazebo + Nav2 + 核心栈）。无显示器时改 gui:=false
ros2 launch nursing_care_gazebo full_demo.launch.py
# 想加快吃药超时演示： ack_timeout_s:=5.0
```

等待约 15–20 s：Gazebo 加载完 5 区场景，Nav2 节点全部 active，日志出现
`task_manager ready (nav_mode=nav2, waypoints=8, patrol=8)`、`med_reminder ready (ack_timeout=15.0s)`、`dashboard listening on http://127.0.0.1:5000`。

浏览器打开 `http://localhost:5000`：顶部两张老人卡片（李爷爷·西北卧室病床 / 王奶奶·西南公共娱乐区轮椅），心率/血氧/电量/在线状态约每秒刷新。

> 不要 Nav2 只演示逻辑：`ros2 launch nursing_care_gazebo full_demo.launch.py gui:=false nav_mode:=sim`，或完全不开 Gazebo：`ros2 launch nursing_care core_stack.launch.py`（`nav_mode=sim`）。

## 幕 1 · 定点巡检

**操作**：点控制台「开始巡检」（或 `POST /api/task {"action":"start_patrol"}`）。

**预期**：
- 「当前任务」显示 `巡检 running`；「巡检」卡片显示 `进度 k/8 航点名称`。
- 机器人从服务台充电位 `home (4.6, −4.2)` 出发，东北→走廊东段 → 康复中心门口 → 康复中心尽头 → 卧室门口 → 李爷爷床边 → 王奶奶所在的公共娱乐区 → 分药柜台 → 回 home。
- 8/8 走完：任务变 `成功`，「巡检」卡片出现本次报告（`patrol_id`、`visited` 8 项、`duration_s`、`success`）。
- 实测（无头，0.22 m/s 限速）：整轮 207 s。

**可讲的点**：巡检途中随时可以点「到点吃药」抢占（见幕 2）；点「取消当前任务」或「回充电位」可中断。

## 幕 2 · 吃药提醒（确认 / 超时升级）

**操作**：点「到点吃药（李爷爷）」（=`POST /api/med/trigger {"elder_id":"elder_li","med_name":"降压药","slot_color":"red"}`）。
要给王奶奶演示：`curl -s -X POST localhost:5000/api/med/trigger -H 'Content-Type: application/json' -d '{"elder_id":"elder_wang","med_name":"活血药","slot_color":"blue"}'`。

**预期**：
1. `med_remind`（优先级 1）**抢占**正在跑的巡检 → 机器人先去 `medicine_desk (1.8, −2.15)` 分药柜台，再到老人处（李爷爷 `bedside (−4.65, 3.05)` / 王奶奶 `living (−3.2, −2.15)`）。
2. 任务 `done` 后「服药提醒」变 `提醒中 reminding`。
3. **不确认**：等 `ack_timeout_s`（默认 15 s）→ 变 `已升级 escalated`，事件 `med_escalated`（升级给陪护端，**不派机器人**）。
4. 点「已协助服药」（或 `POST /api/med/ack {"elder_id":"elder_li"}`）→ `已确认 confirmed`；升级后确认也算数。
5. 任务结束后被抢占的巡检自动恢复继续（调度器 suspended 栈）。

## 幕 3 · 健康异常告警（降噪 / 确认 / 升级）

**操作**（在「在住老人」卡片上）：对李爷爷点「模拟轻微异常」；再单独演示紧急：点「模拟紧急」；确认：告警条的「老人确认：我没事」或「护理端签收」/ 卡片上的「确认我没事」；恢复：点「恢复正常」。

**预期**：
- 轻微异常不会立即报警：手环连续 3 次异常、持续 ≥5 s 才从 `normal` → `待确认 pending_confirm`（降噪）。
- 15 s 内无人确认 → `已升级 escalated`；点确认 → `已确认 acknowledged`。
- 「模拟紧急」：单个越界样本（HR>130 或 <40 或 SpO2<90）→ 立即 `已升级 escalated`，不等 3 次/5 s。
- 点「恢复正常」后需连续 3 次正常才 `解除 resolved`，卡片回到正常（`alerts` 里保留历史记录）。
- 告警期间（`pending_confirm` / `escalated`）task_manager 会**暂停**当前任务，告警确认或解除后自动恢复（事件 `health_alert_interrupt` / `health_alert_resume`）。
- 「模拟离线」：手环离线，卡片显示离线，不触发健康告警。

## 幕 4 · 收尾

点「复位演示」：清空告警 / 任务 / 服药 / 巡检状态（`POST /api/reset`），可从头再演。

## 无 Gazebo 快速冒烟（约 1 分钟）

```bash
source nursing_care_ws/install/setup.bash
/usr/bin/python3 tools/smoke_core_ros.py     # 12 项检查，全部 PASS 时 rc=0
```

脚本自动完成：启动 core_stack(5057 端口) → 巡检 8/8 → 吃药提醒→超时升级→确认 → 轻微告警确认→恢复 → 紧急告警→确认→解除 → reset。

## 常见问题

| 现象 | 原因 / 处理 |
|---|---|
| Nav2 启动头几秒日志刷 `Timed out waiting for transform ... odom` | 正常：Nav2 比机器人 spawn 早，TF 到达后自动恢复 |
| 刚启动就点「开始巡检」出现 `navigate_to_pose failed ... retry 1/3 in 2.0s` | 正常：Nav2 还没完全 active，退避重试后成功（已实测） |
| 机器人/家具网格不显示、`No mesh specified` | 没跑 `tools/fetch_models.py`，或 `GAZEBO_MODEL_PATH` 不含 `turtlebot3_gazebo/models` |
| `ModuleNotFoundError: rclpy._rclpy_pybind11` | 默认 `python3` 不是系统 3.10：`export PATH=/usr/bin:$PATH` 后用 `/usr/bin/python3` |
| pytest 报 `No module named '_pytest.scope'` | 加 `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1` |
