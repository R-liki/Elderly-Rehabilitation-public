# GitHub 同类项目调研（2027-01-01）

用 GitHub 仓库搜索（`mcp__github_oauth__search_repositories`，按 stars 排序）跑了 6 组关键词，记录当时能看到的真实结果（stars 为当时数值，未做二次核实）。

| 关键词 | 命中总数 | 代表仓库（full_name｜★｜一句话） |
|---|---|---|
| `elderly care robot ROS2` | 2 | `NithanNguyen/eldercare-robot-slam-nav`（★1）ROS2 Dashing 的养老机器人 SLAM/Nav 栈，Gazebo/RViz；`HB-cloud-art/Elderly-Care-Robot-System-...`（★1）SpringBoot + Vue + Jetson ROS2 摄像头的看护系统 |
| `elderly care robot` | 81 | `lucylow/medblock`（★4）区块链+AI 医疗陪伴概念；`crystalchang/ElderlyCareRobot`（★2）NTU 毕设；`Tandon-A/CareBot`（★1）低成本看护机器人；`Ranilacp/caremate`（★3）跌倒检测+AI 陪伴；`RealManRobot/AI-Physiotherapy-Robot`（★2）理疗机械臂 |
| `nursing home robot ros2 gazebo` | 0 | 无——养老院/疗养院 + ROS2 + Gazebo 的公开仓库是空白 |
| `ros2 nav2 patrol robot waypoint` | 9 | `parthkeshari/ros2-autonomous-patrol-bot`（★5）Nav2 预定义航点巡检、动态重规划、回原点、带时间戳日志；`TechNinja-01/turtlebot3-ros2-autonomous-patrol`（★0）TurtleBot3 多航点巡检；`shubhankitgautam/turtlebot3_nav2_patrol` 等多篇 TurtleBot3 巡检 |
| `ros2 elderly fall detection turtlebot3` | 0 | 无 |
| `medication reminder robot` | 12 | `cpu25-source/medicine_reminder`（★0）"ROS-based medication reminder robot"；`bangre-16/AI-Emotional-Companion-Robot`（★1）树莓派陪伴机器人含吃药提醒 + caregiver alerts；`EnternalBlue07/CAREMATE`（★0）吃药提醒/依从性/照护者告警；`Eng-Taef20/smart-elderly-care-robot`（★0）可穿戴监测+跌倒+吃药提醒 |

## 结论（对我们项目的定位）

1. **公开项目基本是单点**：要么只做 Nav2 巡检（`ros2-autonomous-patrol-bot` 一类），要么只做吃药提醒/健康监测（`medication reminder robot` 一类），**没有把「巡检 → 吃药提醒（确认/超时升级）→ 健康告警（降噪/确认/升级）」三套状态机放进同一个优先级调度、并和 Nav2 真联动** 的仓库。
2. **疗养院场景 + ROS2 + Gazebo 的公开仓库为 0**（`nursing home robot ros2 gazebo` 命中 0）——我们自建的 5 区世界（12.4 m × 10.8 m，含卧床/轮椅老人、康复平行杠、分药台）不是重复造轮子，可作差异化陈述。
3. 可借鉴的做法（已吸收/对照）：
   - 巡检完成后写报告、留时间戳（取自 `ros2-autonomous-patrol-bot` 的思路 → 我们的 `patrol_report` + SQLite 记录）。
   - 吃药提醒要向"照护者告警"闭环（`AI-Emotional-Companion-Robot` / `CAREMATE` 的 caregiver alerts → 我们的 `reminding → escalated → confirmed` 状态机 + 看板事件）。
   - 手环/可穿戴监测 + 告警（`smart-elderly-care-robot` → 我们的 `band_sim → health_monitor` 降噪确认升级）；我们不照搬其"跌倒检测"（项目口径：不做自动跌倒检测，应急只通知不前往）。
4. 未采用：区块链、LLM 对话陪伴、理疗机械臂等超出本次疗养院巡护范围的方向。

> 说明：搜索结果为当时 API 返回（GitHub 登录账号 `R-liki`，匿名/受限搜索可能漏结果）；未逐一 clone 验证这些仓库的代码质量，仅作选题调研。

## 二次调研（2026-12-31，clone 验证）

用 `gh api search/repositories` 重跑了 `elderly care robot ros2`、`medication reminder robot`、`ros2 nav2 patrol waypoint`、`elderly care robot` 四组关键词，并对 8 个代表仓库做了浅克隆（`/tmp/gh_survey*`，仅本地阅读，未纳入本仓库），逐文件看代码后再决定吸收什么：

| 仓库 | 实际看到的结构 | 吸收 / 不吸收 |
|---|---|---|
| `Tartistbz/ros2-indoor-patrol` | `patrol_manager.py`：白名单 YAML 航点、retry 次数、goal 超时看门狗、`stop_on_failure`、start/stop/status 服务、任务 JSONL 日志 | **吸收**：限定次数的重试 + 超时看门狗 + 「跳过失败航点继续本轮」的显式语义（→ `skip_failed_waypoints` 参数、`PatrolTracker.skip()`、`outcome=completed_with_skips`、`patrol_reports` 落库） |
| `sameernaeem24/ros2-autonomous-navigation` | `nav2_keepalive.py` 监听 `amcl` / `bt_navigator` 生命周期状态，卡在 inactive 时尝试恢复 | **只吸收设计观点**：Nav2 bringup 可能晚于业务节点就绪；本仓库用 `skip_failed_waypoints` 控制，不新增自愈脚本，避免超出「仿真演示」范围 |
| `zyyo1999-ship-it/fishbot-nav2-patrol` | `safety_controller.py` 只订阅 LiDAR 发 `/safety_status`，明确不控制 `/cmd_vel` | **保持现状**：安全监测与控制分层，本项目仍由 Nav2 独占 `/cmd_vel` |
| `EnternalBlue07/CAREMATE` | 设计文档明确 `SCHEDULED → COMMAND_SENT → DISPENSE_CONFIRMED → ACKNOWLEDGED` 或 `FAILED/UNKNOWN`，强调不谎报送达、防重复给药 | **吸收**：`MedicationFlow.fail()`（未送达→failed，事后 ack 不能翻案）、`cooldown_s` 防重复给药、`adherence_stats()` 依从性统计 |
| `cpu25-source/medicine_reminder` | ROS1 + 语音识别 + 人脸识别 + YOLO 药盒检测，带 debounce / remind cooldown | **只吸收工程手法**（debounce/cooldown）；语音、人脸身份、YOLO 检测均超出本项目的隐私边界与演示范围，不引入 |
| `Eng-Taef20/smart-elderly-care-robot` | 2822 行单文件 `application.py`：告警表、家属码、知识库、跌倒判断 | **不吸收**：单体架构与本项目分层不符；跌倒检测按项目口径不做 |
| `parthkeshari/ros2-autonomous-patrol-bot` / `vaishman/Nav2_Multi_Waypoint_Partoller-` | 前者是 Nav2 预定义航点巡检 + JSONL 日志；后者只是 `BasicNavigator.followWaypoints` 的最小示例 | 只借鉴日志/报告思路；`followWaypoints` 一键式路线与本项目「优先级调度 + 可抢占」的需求不符 |

### 结论

1. 公开仓库仍然是「巡检 or 吃药/健康」单点，**没有**把三套状态机放进同一个优先级调度并和 Nav2 联动的项目——本项目的差异化定位不变。
2. 本轮采纳的都是「不改变主题设定」的工程强化：巡检跳过/报告/落库、吃药防重复给药与失败态、手环离线/低电量设备告警、按老人的个体化阈值、看板告警历史与依从性、按 task_id 精确取消（且取消排队/挂起任务不影响当前导航目标）。
3. 明确不采纳：跌倒检测、人脸身份、语音识别、机械臂、LLM 陪伴、区块链——与原有边界一致。
