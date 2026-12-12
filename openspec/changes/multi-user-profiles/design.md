# Design

## Context

- 现状：单一 append-only 日志 `data/bp-log.jsonl`，事件信封 `{schema,id,ts,tz,type,...}`（`app/core/events.py`），全部模块经 `Store.read()` 读全量、`Store.append()` 写入（`app/__init__.py`）。
- 同步只操作 `data/` 单仓库单文件：日志按事件 `id` 并集合并（`logstore.merge_by_id`），而 `data/config.json` 是**整文件级后写者胜**（`sync.py` 的 `_config_is_clean` 分支）。因此"可并发编辑的状态"放日志才不丢数据。
- 打卡目录现存项目根 `config.json` 的 `checkin_items`（代码仓库、手动推送）；打分权重/连续奖励同在 `config.json`。分析口径在 `data/config.json`（数据仓库）。
- 无登录/会话；本地 127.0.0.1 单服务，一机一份、靠 git 跨设备同步，故存在多设备时钟与并发。
- 动机与范围见 proposal.md；行为契约见 specs/（`user-profiles`、`bp-data-log`、`daily-checkin`、`log-sync`）。

## Goals / Non-Goals

**Goals:**
- 用**同一份日志 + 事件归属**承载多用户，读写严格按当前用户隔离。
- 花名册与每人打卡目录作为事件随数据同步，避免整文件冲突丢数据。
- 现有历史无痛归"我"，旧设备因 schema 升版进入只读以避免混用户显示。
- 切换用户即时生效、不串视图。

**Non-Goals:**
- 不做认证/权限：花名册内可自由切换（家庭本地应用）。
- 不做按用户拆分的分析口径/目标（参考线、时段、目标仍全局）。
- 不按用户拆分或切换数据仓库（全员单仓库）。
- 软删除不物理抹除数据。

## Decisions

### 1. 数据承载：单日志 + 事件归属，花名册/目录也用事件
- **选择**：数据事件新增可选 `user`（缺省=内置 `me`）；花名册用 `user` 事件、每人目录用 `catalog` 快照事件，均写入 `bp-log.jsonl`。
- **理由**：日志已按 id 并集合并，`user`/`catalog` 事件并发编辑多设备时**逐条保留**；若塞进 `data/config.json` 会被整文件后写者胜，家人新加的名字/打卡项可能被静默覆盖。目录快照与引用其 id 的 `habit` 事件同处一文件，随同步一起走，标签永远可解析。
- **替代**：每用户一个日志文件（同步多文件、合并复杂，弃）；花名册/目录放 `data/config.json`（整文件覆盖，弃）；放代码仓库 `config.json`（不随数据同步，弃）。
- **快照 vs 增量**：目录取"整份快照、最新胜"而非逐项 add/remove 增量——合并更简单，且天然保留删除项墓碑（历史可解析）。花名册同理"最新胜"。

### 2. 归属与默认用户
- **选择**：`user` 字段存 `user_id`；缺失即 `me`（"我"）。内置 `me` 恒定存在（无需 `user` 事件），不可改名/删除。`user_id` 新建时用 uuid，永不复用。
- **理由**：现有 285 条 reading 等事件无 `user`，缺省归 `me` 即完成迁移，不重写日志；`me` 作为隐式内置用户简化花名册。
- **决胜**：同一 `user_id` 的多条 `user`/`catalog` 事件取 `(ts, id)` 最大者，保证各设备推导一致。

### 3. 当前用户：前端持有 + 请求作用域，服务端强制
- **选择**：当前用户存前端 `localStorage`（`steadybp.currentUser`），所有 API 请求携带 `user`（查询参数）；服务端在请求作用域解析该值为 `current_user`（未知/失效→`me`），`Store.read()` 据此过滤、`Store.append()` 强制写 `user=current_user`。
- **理由**：多标签页各自独立、切换不写配置、与已有 `steadybp.activeView` 风格一致；把解析收敛到 Store 一处，避免逐个端点漏改。写入强制归属，不信任客户端传的归属值。
- **替代**：服务端保存"当前用户"于配置（多标签页互相打架，弃）。
- **无请求上下文**（如测试直接 `store.append`）：`current_user` 回退 `me`，保持既有测试绿。

### 4. 隔离的读取语义（含两个易错点）
- **元数据事件不按用户过滤**：`user`、`catalog` 事件是全局花名册/目录，读取花名册与解析当前用户目录时必须扫描**全部**此类事件，不能被当前用户过滤掉。为此提供 `Store.meta_events()`（读全部 `user`/`catalog`/旧 `checkin_item`），数据模块仍用 `Store.read()`（仅当前用户的数据事件）。
- **撤回全局生效**：`read_log` 先以**全部**原始事件求出被 `retract` 的目标 id 集合，再从当前用户可见事件中剔除，避免某用户的墓碑在他人视角下失效导致记录"复活"。
- **数据读取**：`data_log`、`analysis`、`checkin` 的 `habit`/`note`/历史/日历/钻取一律只取当前用户事件；打卡目录由 `meta_events()` 中该用户最新 `catalog` 派生。

### 5. 迁移与版本
- **schema 1→2**：`CURRENT_SCHEMA` 升为 2。旧版本读到 schema 2 进入只读（`read_log` 现有 `readonly = max_schema > current` 机制），避免其不加过滤地混显所有用户。
- **历史归属**：schema<2 的事件读取时升版（仅改版本号，字段不变），无 `user` 视为 `me`。
- **目录一次性迁移（惰性回退）**：升级后，若 `me` 尚无 `catalog` 事件，读取端直接回退使用旧 `config.json checkin_items`（缺失则用内置默认 12 项），读取本身**不写日志、无副作用**；当 `me` 首次增删打卡项时，把整份清单快照为一条 `catalog` 事件。此后以 `catalog` 事件为准，旧配置忽略。相比"首次启动立即追加固定 id 事件"，惰性回退避免了应用启动写副作用，也不会打乱既有测试对原始日志行数的断言。项目根 `config.json` 的 `checkin_items` 随后废弃。
- **权重/奖励**：`checkin_weights`、`checkin_streak_bonus` 仍为全局共用（留在项目根配置），仅"计算按用户事件"。

### 6. 新用户目录
- **选择**：新建用户时追加一条 `catalog` 事件，内容为**内置默认 12 项**的副本（id/label/group 原样，deleted=false），**不**复制"我"的目录（"我"可能含私人自定义项）。
- **理由**：开箱有可用清单，又不泄漏/串用他人目录。

### 7. 前端：顶栏切换控件与切换刷新
- **布局**：`templates/index.html` 的 `.topbar` 增加右侧容器（`margin-left:auto`），按钮显示当前用户名；点击弹出花名册弹层 + 新建输入框（回车新建并切换）。沿用现有 `showConfirm`/弹层的遮罩、Esc、点击外部关闭等交互习惯。
- **请求带用户**：改造 `apiGet/apiPost/apiDelete` 统一附加 `user=当前用户`。
- **切换刷新**：切换用户后清除并重渲染**当前视图**（必要时 dispose ECharts 实例后重建），其余视图在切换到其标签时本就每次 `renderModule` 重新拉取，天然刷新。删除当前用户→切回 `me` 并刷新；改名→更新按钮文案。
- **失效回退**：加载时若 `localStorage` 用户不在花名册，回退 `me`。

### 8. 新增/变更的后端接口
- `GET /api/users`：活动花名册（含隐式"我"）。
- `POST /api/users` `{name}`：新建（校验后追加 `user` 事件 + 默认 `catalog` 事件），返回新用户。
- `POST /api/users/<id>/rename` `{name}`：改名（追加 `user` 事件）；拒绝对 `me` 或重名。
- `DELETE /api/users/<id>`：软删除（追加 `deleted` 用户事件）；拒绝 `me`。
- 上述写操作在只读模式下拒绝。

## Risks / Trade-offs

- **[时钟偏移致"最新"选错]** → 以 `(ts,id)` 稳定决胜；家庭场景同一操作极少在两台设备同时改同一用户，偏移风险低，可接受。
- **[迁移重复生成目录事件]** → 惰性回退只在首次增删时快照一次；读取无副作用，反复读取或多次增删不会重复追加默认项。
- **[漏改某个端点导致串数据]** → 隔离收敛到 `Store` 的请求作用域解析，并对每个数据端点加"切换用户后不可见"用例。
- **[旧设备混显]** → schema 升版令旧设备只读；需各设备升级后再写。
- **[撤回落在他用户 id]** → id 为不可猜 uuid；家庭本地应用可接受，必要时后续加归属校验。
- **[重渲染泄漏图表实例]** → 切换/重建前 dispose 旧 ECharts。
- **[日志体积增大]** → 仅少量 `user`/`catalog` 事件，可忽略。
- **[回滚]** → 事件与迁移均为追加，不改写历史；回滚到旧代码会因 schema 2 进入只读但不丢数据。

## Migration Plan

1. `CURRENT_SCHEMA` 升到 2；读取端对 schema<2 事件升版，缺 `user` 归 `me`。
2. 惰性迁移：`me` 无 `catalog` 事件时读取端回退旧 `config.json checkin_items`（缺失用内置默认）；首次增删目录时整体快照为一条 `catalog` 事件，幂等且无启动写副作用。
3. 各数据端点经 `Store` 自动按 `current_user` 过滤/归属；花名册与目录走 `meta_events()`。
4. 前端上线切换控件与请求带用户；用户选择存 `localStorage`。
5. 验证：现有测试（不带 user）应仍全绿（默认 `me`）；新增隔离/迁移/CRUD 用例。
