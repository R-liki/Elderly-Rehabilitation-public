# 颐护智伴(居家版)· 后端

面向居家养老的多模态生活协助与健康异常响应机器人。
**只做提醒、确认、通知,不构成医疗诊断;阈值是演示参数。** 本仓库按要求**不含前端页面**。

## 现在做到哪一步

| 阶段 | 内容 | 状态 |
|---|---|---|
| S0 | 口径 / 资产 | 口径已落到代码;老人模型未导入 |
| S1 | 户型 / 地图 / 航点 | Gazebo + Nav2 已实跑, 数字见 [指标](docs/metrics.md) |
| S2 | 巡检 + 日志 + 报告 | 后端仿真通过 |
| S3 | 语音指令 + 调度 | 后端仿真通过;无真实 ASR / TTS / 人体检测模型 |
| S4 | 单臂取物 | Gazebo 里相机识别 → 抓取 → 放托盘 → 递送已跑通(自带 IK + 力矩控制; **未用 MoveIt**) |
| S5 | 健康 / 服药 / 通知 | 后端仿真通过 |
| S6 | 联调 / 演示 / 材料 | 后端回归完成;视频、申报书、PPT 未做 |

**开工前请先读 [`docs/doc_issues.md`](docs/doc_issues.md)**:v1.0 的臂座高度、遥控器摆向和到位门限按现值抓不到。

## 运行

先把 `.env.example` 复制成 `.env` 并填好 `DATABASE_URL`（PostgreSQL 连接串）：

```bash
cp .env.example .env                 # Windows: copy .env.example .env
npm install && npm run build
npx next start -H 127.0.0.1          # 只监听本机
```
`next build` 阶段就会读取 `DATABASE_URL`，不设会直接报 `DATABASE_URL is required`（不需要当时就连得上库）。
首次启动自动建表。局域网访问请设置 `HOME_CARE_API_TOKEN`,请求带 `x-api-key`。
`GET /` 返回全部接口清单。

## 常用接口(POST 一律 `Content-Type: application/json`)

| 接口 | 说明 |
|---|---|
| `GET /api/state` | 总览(`?show_names=1` 才带称呼) |
| `POST /api/voice {text}` | 模拟语音 |
| `POST /api/task {action}` | start_patrol / start_fetch / return_home / cancel / reset |
| `POST /api/med/trigger {elder_id}` · `/api/med/ack {task_id, source}` | 吃药 |
| `POST /api/health/ack {alert_id, source, then}` | `voice/screen/page`=老人确认;`caregiver/family`=处理完毕 |
| `POST /api/sim/band {mode}` · `/api/sim/fault` | 演示与故障注入 |
| `GET /api/notifications` · `/api/alerts/:id` · `/api/summary` | 家属 / 护理端 |
| `GET /api/patrol/reports/:id?format=md` · `/api/export/*.jsonl` | 导出 |
| `GET /api/metrics` | 只按实际记录统计,无样本写"待测" |
| `POST /api/robot/estop {engaged}` | 软件急停 |

## 测试

```bash
npx vitest run                                              # 引擎 + 随机压力(不需要服务)
HOME_CARE_URL=http://127.0.0.1:3000 npx vitest run          # 加上 HTTP/数据库(会清空数据)
python3 tools/smoke_home_core.py --rounds 10                # 三幕连续批跑(会清空数据)
python3 tools/check_home_geometry.py && python3 tools/arm_reachability.py
python3 tools/export_layout.py --check
```
改布局只改 `tools/home_layout.py`,再按下一节末尾的顺序重新生成。

## 在 Gazebo 里跑

```bash
bash tools/setup_ros_env.sh                 # ROS 2 Humble + Gazebo 11 + Nav2, 约 10 GB, 不要求 Ubuntu
source ~/home_care_ros/env.sh
xvfb-run -a ros2 launch home_care_gazebo home_sim.launch.py api_base:=http://127.0.0.1:3000   # 有显示器可去掉 xvfb-run 并加 gui:=true
curl -X POST localhost:3000/api/robot/mode -H 'content-type: application/json' -d '{"mode":"external"}'   # 后端改用 Gazebo 执行
python3 tools/gazebo_acceptance.py --laps 2 --fetches 6 --items remote,cup --interrupts 1    # 真值验收(会清空数据)
```
4 核 4 GB、无 GPU 可跑。老人模型仍是圆柱占位; 手环、语音、人体检测仍为模拟。
改机器人或布局后依次运行: `arm_reachability.py` → `export_layout.py` → `build_home_robot.py` → `build_home_world.py` → `generate_home_map.py`。

## 文档
[架构](docs/architecture.md) · [演示脚本](docs/demo_script.md) · [指标](docs/metrics.md) · [审查记录](docs/review_log.md) · [证据](docs/evidence/) · [来源](docs/CREDITS.md)
