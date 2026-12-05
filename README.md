# SteadyBP

个人血压行为干预工具：每日打卡 + 血压/体重腰围记录 + 趋势分析 + 基于 git 的跨设备同步。

- **后端**：Python + Flask（本地服务）
- **前端**：原生 HTML + ECharts（静态资源本地打包，可离线渲染）
- **数据**：单一 append-only 纯文本事件日志 `data/bp-log.jsonl`，可 git diff / merge
- **只存事实**：均值、聚类、时段标签、拟合等全部在分析时由原始读数现算，不写入日志、不缓存

## 启动

```bash
python -m pip install -r requirements.txt
python run.py
# 浏览器打开 http://127.0.0.1:5000
```

运行测试：

```bash
python -m pytest tests -q
```

## 数据模型（`data/bp-log.jsonl`）

每行一条 UTF-8 JSON 事件，必含 `schema`、`id`、`ts`、`type`、`tz`：

- `reading`：`arm`（"L"/"R"）、`sys`、`dia`、可选 `hr`
- `habit`：`done`（当日完成的打卡项 id 列表）
- `body`：`weight` 和/或 `waist`

更正以**新增事件**表达（append-only）；读取按 `id` 并集合并。分析口径（聚类惩罚、日界、时段边界、参考线、目标）在 `data/config.json`，带 `caliber_version`，与数据日志分离。

## 日历与聚类

- 生物日：本地 **05:00** 为界，00:00–05:00 归前一日。
- 大次：对一天读数做 1D 最优分段（惩罚选 K，K∈1..4）。固定时间阈值不参与判据。
- 时段：早[05–10)、中[10–14)、下[14–18)、晚[18–05)，可配。

## 历史 xlsx 导入

`scripts/import_xlsx.py` 把 `2026血压记录.xlsx` 的每行转换为 `reading` 事件（同行左右臂各一条），写入 `data/bp-log.jsonl` 作为历史数据。只读源文件、打印前后 sha256 以证明未修改，确定性 id（`imp-<row>-L/R`）保证可重复运行幂等。

已按真实表格确认的布局（`--start-row 2 --end-row 287`）：

| 列 | 含义 |
| --- | --- |
| A | 日期（按天合并单元格，脚本向下填充） |
| B | 测量时间 |
| D/E | 左臂 收缩压/舒张压 |
| F/G | 右臂 收缩压/舒张压 |
| H | 脉搏 |

列映射不同时可用 `--date-col/--time-col/--left-sys-col/...` 覆盖。已对 `2026血压记录.xlsx` 执行，产出 269 条 reading（L=97、R=172）覆盖 53 天，源文件哈希前后一致。

```bash
python scripts/import_xlsx.py --xlsx 2026血压记录.xlsx --dry-run   # 先预览，不写文件
python scripts/import_xlsx.py --xlsx 2026血压记录.xlsx             # 追加到 data/bp-log.jsonl
```

## 跨设备同步（GitHub 私有仓库）

1. 新建 GitHub **私有**仓库，配置远端：

   ```bash
   git remote add origin git@github.com:<you>/SteadyBP.git
   ```

2. `data/` 已被放行纳入版本控制（`git check-ignore data/bp-log.jsonl` 应无输出）。凭据（PAT / SSH key）**绝不入库**：使用系统凭据助手或环境变量，仓库与日志中不得出现令牌。

3. 点击界面「同步」，或调用 `POST /api/sync`。流程：fetch → 本地快照提交 → 按 `id` 并集合并 → 写回 → 提交 → 集成远端历史（`ours` 策略，不做行级合并）→ push。完成后报告本地/远端各新增条数；同 `id` 内容冲突则暂停并提示人工裁决（界面列出两条候选，逐条选择"保留本地/采用远端"后带 `resolutions` 重新调用 `POST /api/sync` 继续）；离线/推送失败时本地数据不丢、可重试。

## 模块化扩展约定

核心壳不含任何具体业务逻辑，按「manifest 注册 + 前向兼容」组织，便于后续无侵入接入新模块（如锻炼计划、饮食推荐）。

每个模块（`app/modules/<id>/__init__.py`）声明 `MANIFEST`：

```python
MANIFEST = {
    "id": "exercise",                      # 全局唯一
    "name": "锻炼",
    "nav": {"label": "锻炼", "order": 5},  # 前端导航
    "blueprint": bp,                        # Flask 蓝图（可为 None）
    "url_prefix": "",                       # 路由前缀
    "event_types": ["exercise_session"],    # 本模块产生的数据日志事件类型
    "charts": ["trend"],                    # 前端图表渲染器入口（约定式）
}
```

注册步骤：

1. 在 `app/modules/` 下新建包，定义 `bp` 与 `MANIFEST`。核心的 `discover()` 会自动发现并注册蓝图；无 `MANIFEST` 的目录会被忽略。
2. 事件类型写入 `bp-log.jsonl`；后端用 `app.core.events.validate_event` 校验自身事件，**不要**写派生值。
3. 前端导航由 `/api/modules` 自动生成；需要图表的模块在 `static/js/` 提供渲染器并在注册表里登记。

前向兼容要求（核心保证）：

- 读端 MUST 容忍未知 `type` 与已知类型上的未知字段：原样保留、跳过业务处理、不报错、不改写。
- 同步的 `id` 并集合并写回 MUST 保留所有未知事件与字段。

这样旧版本软件读写新模块数据既不丢也不崩。
