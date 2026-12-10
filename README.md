# SteadyBP

个人血压行为干预工具：每日打卡与备注 + 血压/体重腰围记录 + 趋势分析 + 基于 git 的跨设备同步。

- **后端**：Python + Flask（本地服务）
- **前端**：原生 HTML + ECharts（静态资源本地打包，可离线渲染）
- **数据**：单一 append-only 纯文本事件日志 `data/bp-log.jsonl`，可 git diff / merge
- **只存事实**：读数类的均值、聚类、时段标签、拟合等全部在分析时由原始读数现算，不写入日志、不缓存（打卡的分值与奖励是写入时固化的快照，见下文）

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

## 界面

- **记录**：录入血压读数（左/右臂，可选心率）与体重/腰围，并列出最近记录。删除某条记录会先弹出应用内确认框，确认后写入 `retract` 墓碑（不改写日志）。
- **打卡**：按「必做 / 加分 / 每周」分组勾选；「每周」下方是「今日备注」，保存为 `note` 事件，点击日历某天后该日备注显示在详情卡片中。日历下方的「历史打卡分值」柱状图堆叠展示基础分与连续达标奖励分，双击打开大图。
- **分析**：左侧筛选期段（早/中/下/晚）、来源（左臂/右臂/心率）与聚合方式（均值/最小值/最大值/平铺）；可切换交叉组合、多项式拟合曲线（阶数 1–6）、参考线，并自定义高压/低压/心率颜色。血压使用双轴（mmHg / bpm），体重与腰围各自成图；点击数据点可下钻当天详情。仅平铺与体重/腰围视图右上角提供「拷贝图中数据」，按图中顺序导出并附格式说明，无数据时提示并清空剪贴板。
- **同步**：填写私有数据仓库 SSH 地址后一键同步并显示进度；同 `id` 内容冲突时逐条裁决，可协作式取消。详见下文。

## 数据模型（`data/bp-log.jsonl`）

每行一条 UTF-8 JSON 事件，必含 `schema`、`id`、`ts`、`type`、`tz`：

- `reading`：`arm`（"L"/"R"）、`sys`、`dia`、可选 `hr`
- `habit`：`items`（当天全部打卡项 id 快照，含未勾选）、`done`（其中已勾选的 id 子集）、`achieved`（写入时当天必做是否全部完成；旧事件缺省时按快照推导）、`score`（写入时按分组权重算出的当日分值；旧事件缺省时按快照与当前权重推导）、`bonus`（写入时按连续达标段算出的累计奖励分；旧事件缺省时按达标历史与当前规则推算）
- `checkin_item`：旧版打卡项目录变更（`op` 为 `"add"`/`"remove"`、`item_id`），仅用于还原升级前的历史日
- `body`：`weight` 和/或 `waist`
- `note`：`text`（自由文本，≤200 字；同一天以最新一条为准，空内容即清除），写入时归属服务器当前生物日，用于打卡页「今日备注」
- `retract`：`target`（要隐藏的事件 `id`），读取时跳过目标事件，日志本身不重写

每日分值按分组权重累加，权重在项目根 `config.json` 的 `checkin_weights`（默认 必做 3 / 加分 2 / 每周 1，可自行调整）；分值写入 `habit.score` 并随数据仓库同步，未打卡日按 0 分补齐。打卡页日历下方的「历史打卡分值」柱状图由 `GET /api/checkin/history` 提供，按基础分（达标深蓝、部分打卡浅蓝）与奖励分（绿色）堆叠绘制，双击可打开大图并用鼠标悬停/单击查看某天的日期、基础分、奖励与合计。

连续达标奖励另按天累计并记入 `habit.bonus`：连续达标（当天必做项全部完成）满 7 天得 A1，此后每天累加 1 分；连续满 1 / 3 / 6 个自然月、满 1 年时分别叠加 A2 / A3 / A4 / A5；满 1 年后日累加变为 2 分，此后每满一个自然月加 A6、每满一个自然年加 A7，且每多一年日累加再 +1。任何未达标日（含部分打卡）都会清零连续段。奖励参数在项目根 `config.json` 的 `checkin_streak_bonus`（默认 a1=3、a2=6、a3=12、a4=24、a5=48、a6=8、a7=60），随代码仓库同步。

打卡项目录保存在项目根目录 `config.json` 的 `checkin_items`（随代码仓库同步）：每项含永不复用的唯一 `id`、完整 `label`、`group`（`must`/`bonus`/`weekly`）和 `deleted` 标记。删除只置 `deleted` 并从当前清单隐藏；历史日按各自的 `habit.items` 快照原样展示，因此后续增删项不会改变过去某天的打卡详情。`habit` 事件随 `data/` 私密仓库同步，换设备后日历与历史详情可无损恢复。

更正以**新增事件**表达（append-only）；读取按 `id` 并集合并。分析口径（聚类惩罚、日界、时段边界、参考线、目标）在 `data/config.json`，带 `caliber_version`，与数据日志分离，并**随私有数据仓库一起 git 跟踪**：多设备同步时往返保存；本地未改动时采用远端更新，本地有未同步的修改时以本地为准，新设备首次同步会自动从远端恢复。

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

## 跨设备同步（私有数据仓库）

`data/` 本身是一个**独立的 git 仓库**，`origin` 指向私有数据仓库（`SteadyBP-data`）。项目仓库的 `.gitignore` 完全忽略 `data/`：公开的代码仓库里永远没有健康数据，同步也**只操作 `data/` 这个仓库**，不会 fetch / commit / push 项目代码——代码由你自己推送管理。

1. **新设备**克隆项目代码后，在「同步」页配置远端 SSH 地址，再点击「同步」：若 `data/` 不存在，会先自动创建并初始化为独立仓库，再按 `git_url` 关联 origin、拉取远端全部数据并写回本地。也可以手工预置：

   ```bash
   mkdir data && cd data
   git init -b main
   git remote add origin git@github.com:<you>/SteadyBP-data.git
   git fetch origin main
   git checkout -B main origin/main
   ```

   同步页顶部可直接填写或修改**远端仓库 SSH 地址**，保存在项目根目录的 `config.json`，并随 SteadyBP **代码仓库**跟踪提交（只有地址，不含任何凭据）。地址必须是 SSH 形式，例如 `git@github.com:<you>/SteadyBP-data.git`；本地 git 配置了别名时也可填别名形式（如 `git@celestezj:celestezj/SteadyBP-data.git`）。仓库网页地址由仓库路径自动推断为 `https://github.com/<owner>/<repo>`。未配置（或清空）时「同步」按钮置灰不可点。

   ```json
   {
     "git_url": "git@github.com:<you>/SteadyBP-data.git",
     "branch": "main",
     "data_path": "bp-log.jsonl"
   }
   ```

   - 当前配置的 SSH 地址会同步到 `data/` 的 `origin`，修改后下次同步即生效；`branch` 默认 `main`。
   - `data_path` 是日志在数据仓库中的路径（默认根目录 `bp-log.jsonl`），仓库里的其它文件（README、`.gitattributes`、分析口径 `config.json` 等）会被保留。
   - 两份配置分工明确：项目根 `config.json` 只放同步地址等仓库元信息，随代码仓库提交；`data/config.json` 只放分析口径，随数据仓库提交。
   - 凭据（PAT / SSH key）**绝不入库**：使用系统凭据助手或 SSH agent，仓库与日志中不得出现令牌；页面只接受 SSH 地址，不会保存或展示凭据。

2. 点击界面「同步」，或调用 `POST /api/sync/jobs` 启动任务并轮询 `GET /api/sync/jobs/<id>`。流程：弹出版本进度窗口 → 在 `data/` 内 fetch → 按 `id` 并集合并 → **原子写回**本地日志 → 提交本地快照 →（远端有新提交时）记录合并 → push 到私有仓库。`data/config.json`（分析口径）同样纳入提交与推送：本地无改动时采用远端的新口径，本地有改动时以本地为准，本地缺失（如新设备）时从远端恢复。完成后报告推送/拉取条数；同 `id` 内容冲突则暂停并提示人工裁决（界面列出两条候选，逐条选择"保留本地/采用远端"后继续）。

3. 「取消」是协作式的：当前正在执行的单条 git 命令会跑完，之后不再进入下一步；绝不 kill git、绝不 `reset --hard`。最坏情况是"本地已合并但未推送"，下次同步会继续；离线/推送失败时本地数据同样不丢、可重试。

> 项目仓库已通过 `git rm --cached -r data` + `.gitignore` 的 `data/` 与之解耦。若在另一台设备上重新克隆：代码仓库克隆后，把私有数据仓库克隆/检出到 `data/` 即可，同步随后只在该目录内工作。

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
    "charts": ["trend"],                    # 图表元信息，当前仅透传给前端
}
```

注册步骤：

1. 在 `app/modules/` 下新建包，定义 `bp` 与 `MANIFEST`。核心的 `discover()` 会自动发现并注册蓝图；无 `MANIFEST` 的目录会被忽略。
2. 事件类型写入 `bp-log.jsonl`；后端用 `app.core.events.validate_event` 校验自身事件，**不要**写派生值。
3. 前端导航由 `/api/modules` 自动生成，按钮文字取 `nav.label`。模块页面渲染器在 `static/js/app.js` 的 `renderers` 表里按模块 `id` 登记；未登记的模块显示占位提示。`MANIFEST` 的 `charts` 字段目前只作为元信息透传，壳尚未消费。

前向兼容要求（核心保证）：

- 读端 MUST 容忍未知 `type` 与已知类型上的未知字段：原样保留、跳过业务处理、不报错、不改写。
- 同步的 `id` 并集合并写回 MUST 保留所有未知事件与字段。

这样旧版本软件读写新模块数据既不丢也不崩。
