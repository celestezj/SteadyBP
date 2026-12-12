# bp-data-log Specification

## Purpose

定义一份 append-only、纯文本、可 git 同步的原始健康事件日志：只保存用户录入的原始事实（血压读数、打卡、体重腰围、每日备注）与撤回墓碑，并由既有 xlsx 历史一次性导入，作为所有分析的可信数据源。

## Requirements

### Requirement: 原始事件日志存储

系统 SHALL 将所有数据保存为单一的 append-only 纯文本事件日志 `data/bp-log.jsonl`，每行一条 UTF-8 JSON 事件；事件一旦写入不得就地修改，更正以新增事件表达。每条事件 MUST 包含 `schema`（协议版本整数）、`id`（全局唯一）、`ts`（时间戳）与 `type`（事件类型）字段。

#### Scenario: 追加一条事件
- **WHEN** 用户新增一条读数或打卡记录
- **THEN** 系统在日志末尾追加一行合法 JSON，已有行内容与顺序保持不变

#### Scenario: 日志为可合并纯文本
- **WHEN** 检查该数据文件
- **THEN** 它是逐行 JSON 的纯文本，不包含二进制内容，可被 git 逐行比较与合并

### Requirement: 事件类型与字段

系统 SHALL 支持 `reading`、`habit`、`checkin_item`、`body`、`note`、`retract`、`user`、`catalog` 八类事件，每类事件 MUST 只描述一项原始事实。由读数现算的派生值（均值、趋势、聚类、时段标签、拟合）MUST NOT 写入日志；`habit` 的 `achieved`/`score`/`bonus` 例外，它们是写入时按当时目录与规则固化的结果快照，使历史在目录、权重或规则变化后仍可准确复现。

#### Scenario: 记录一次手臂读数
- **WHEN** 用户录入一次左臂测量，高压 131、低压 94、心率 76
- **THEN** 系统写入一条 `type: "reading"`、`arm: "L"`、`sys: 131`、`dia: 94`、`hr: 76` 的事件

#### Scenario: 心率可缺省
- **WHEN** 用户只录入高压与低压、不录心率
- **THEN** 系统写入的 reading 事件不含 `hr` 字段，且记录仍然成功

#### Scenario: 打卡记录目录快照与结果
- **WHEN** 用户在某天勾选打卡项
- **THEN** 系统写入的 `habit` 事件含 `items`（当天全部打卡项 id，含未勾选）与 `done`（已勾选子集），并固化 `achieved`、`score`、`bonus`

#### Scenario: 记录体重或腰围
- **WHEN** 用户录入体重和/或腰围
- **THEN** 系统写入一条 `body` 事件，含 `weight` 或 `waist` 中至少一项

#### Scenario: 记录每日备注
- **WHEN** 用户在某生物日填写备注并保存
- **THEN** 系统追加一条 `type: "note"`、`text` 为该内容的 `note` 事件并归属该生物日；同日再次保存以最新一条为准，保存空内容即清除该日备注

#### Scenario: 撤回一条记录
- **WHEN** 用户删除一条读数或体重/腰围记录
- **THEN** 系统追加一条 `type: "retract"`、`target` 为该事件 `id` 的墓碑，读取时跳过目标事件，而日志中该事件原行保持不变

#### Scenario: 旧版目录变更事件
- **WHEN** 读取到旧版 `checkin_item` 事件
- **THEN** 其含 `op`（`"add"`/`"remove"`）与 `item_id`，仅用于还原引入快照前的历史日

#### Scenario: 不存读数派生值
- **WHEN** 检查日志中所有事件
- **THEN** 不存在由原始读数计算得到的均值、趋势线、大次划分或早/中/下/晚时段标签等字段

#### Scenario: 记录用户档案事件
- **WHEN** 新建、改名或删除一名用户
- **THEN** 系统追加一条 `type: "user"` 的事件承载该花名册变更，而非改写既有事件

#### Scenario: 记录打卡目录事件
- **WHEN** 用户增删其打卡目录中的项目
- **THEN** 系统追加一条 `type: "catalog"` 的目录快照事件，而非改写既有事件

### Requirement: 协议版本兼容

系统 SHALL 依据事件的 `schema` 字段处理版本兼容：读到高于当前软件支持版本的日志时 MUST 进入只读模式并提示用户升级软件，禁止写入；读到低于当前版本的日志时 MUST 在读取时自动迁移为当前版本；写入时 MUST 始终使用当前版本号。

#### Scenario: 遇到更高版本的日志
- **WHEN** 日志中存在 `schema` 大于当前软件支持版本的事件
- **THEN** 系统以只读模式展示数据并提示"数据来自新版本软件，请先升级"，拒绝写入

#### Scenario: 迁移更低版本的日志
- **WHEN** 日志中存在 `schema` 低于当前版本的事件
- **THEN** 系统在读取时自动将其迁移为当前版本并可正常读写

### Requirement: 未知事件类型与前向兼容

系统 SHALL 对未知事件保持前向兼容：读取到当前软件不认识的 `type` 时 MUST 原样保留该事件（不报错、不丢弃、不改写其内容），仅跳过其业务处理；已知事件中出现未知字段时 MUST 保留该字段而非剥离。同步的并集合并写回时 MUST 同样保留所有未知事件与其未知字段。

#### Scenario: 旧版本读取新模块事件
- **WHEN** 日志中出现由后续模块产生、当前软件不认识的 `type` 的事件
- **THEN** 系统跳过该事件的业务处理，不报错，且该事件在文件中保持原样

#### Scenario: 未知字段不被剥离
- **WHEN** 一条已知 `type` 的事件带有当前软件未定义的额外字段
- **THEN** 读取与合并写回后该额外字段仍然存在

#### Scenario: 合并时不丢弃未知事件
- **WHEN** 同步时本地与远端日志按 `id` 取并集
- **THEN** 所有未知类型事件均进入并集结果，不因无法解析而被丢弃

### Requirement: 历史 xlsx 一次性导入

系统 SHALL 提供从 `2026血压记录.xlsx` 的一次性导入：将该表每一行解析为一条或多条 `reading` 事件（时间、手臂、高压、低压、心率），导入后由分析层重新聚类；导入过程 MUST NOT 修改或回写原 xlsx 文件。

#### Scenario: 导入历史记录
- **WHEN** 用户执行历史导入
- **THEN** xlsx 中每行有数值的测量被转换成对应的 reading 事件写入日志，且原 xlsx 文件内容保持不变

#### Scenario: 同一行含左右臂
- **WHEN** xlsx 某一行同时包含左臂与右臂的数值
- **THEN** 系统为该行生成左、右臂各一条 reading 事件

### Requirement: 事件的用户归属

系统 SHALL 在事件信封携带可选 `user`（用户 `user_id`）字段标明归属。不含 `user` 的事件 MUST 视为归属内置用户"我"。写入时 MUST 由服务端强制写入当前用户归属，客户端传入的归属 MUST NOT 被信任；读取与同步写回 MUST 原样保留该字段。

#### Scenario: 缺省归属默认用户
- **WHEN** 读取一条不含 `user` 的旧事件
- **THEN** 该事件视为归属"我"

#### Scenario: 写入强制归属当前用户
- **WHEN** 当前用户为 B，B 保存一条读数
- **THEN** 新事件的 `user` 为 B，与请求体中的任何归属无关

#### Scenario: 归属字段随同步保留
- **WHEN** 同步对本地与远端事件按 id 并集合并写回
- **THEN** 每条事件的 `user` 字段保持不变

### Requirement: 用户档案事件

用户花名册 MUST 以 `user` 事件承载：新增/改名写一条含 `user_id` 与 `name` 的 `user` 事件，软删除写一条含 `deleted` 的 `user` 事件。同一 `user_id` 的状态 MUST 取时间最新的一条，以 `(ts, id)` 稳定决胜以保证各设备推导一致。内置"我"的 `user_id` 固定保留，MUST NOT 被改名或删除。

#### Scenario: 新建以事件表达
- **WHEN** 新建用户"爸爸"
- **THEN** 追加一条 `type: "user"`、`user_id` 为新分配 id、`name` 为"爸爸"的事件

#### Scenario: 改名以最新事件为准
- **WHEN** 同一 `user_id` 先后有两条不同 `name` 的 `user` 事件
- **THEN** 花名册显示时间最新（`(ts, id)` 较大）那一条的 `name`

#### Scenario: 软删除
- **WHEN** 追加一条该 `user_id` 含 `deleted: true` 的最新事件
- **THEN** 该用户从花名册隐藏

### Requirement: 打卡目录事件

每名用户的打卡目录 MUST 以 `catalog` 事件承载完整快照（含 `user_id` 与 `items`，每项含 id/label/group/deleted）。同一用户的目录 MUST 取时间最新的快照（以 `(ts, id)` 决胜）。快照 MUST 保留已删除项作为墓碑，使历史 `habit.items` 引用的 id 永远可解析出标签与分组。

#### Scenario: 目录按用户独立
- **WHEN** 用户 A 与用户 B 各自持有 `catalog` 事件
- **THEN** 读取 A 时只用 A 的快照，B 的目录不影响 A

#### Scenario: 保留删除项墓碑
- **WHEN** 某打卡项被删除后再次保存目录快照
- **THEN** 该快照仍含该项且 `deleted` 为真，历史日仍可解析其标签

#### Scenario: 以最新快照为准
- **WHEN** 同一用户存在多条 `catalog` 事件
- **THEN** 采用时间最新（`(ts, id)` 较大）的一条

### Requirement: 历史归属迁移与版本升级

升级后，日志中所有不含 `user` 的历史事件 MUST 归属"我"。项目根 `config.json` 的 `checkin_items` MUST 一次性转换为"我"的 `catalog` 事件（保持 id/label/group/deleted 原样）：升级后的读取阶段 MUST 先沿用旧清单且不改写日志，待"我"首次增删打卡项时再整份快照为一条 `catalog` 事件，此后以该事件为准（惰性、幂等、无启动写副作用）。数据协议 `schema` MUST 升版；旧版本读到新版本日志 MUST 进入只读并提示升级，以免跨用户混杂显示。

#### Scenario: 历史事件归默认用户
- **WHEN** 升级后读取升级前写入的事件
- **THEN** 全部归属"我"，历史读数与打卡可在"我"名下正常展示

#### Scenario: 目录一次性迁移
- **WHEN** 升级后存在旧 `config.json` 的 `checkin_items`，且"我"首次增删打卡项
- **THEN** 系统把该清单整份快照为一条等价 `catalog` 事件，id/label/group/deleted 保持不变；升级后的纯读取不生成事件、不改写日志

#### Scenario: 旧版本只读
- **WHEN** 旧版本软件读到 `schema` 高于其支持版本的日志
- **THEN** 进入只读并提示升级，拒绝写入

### Requirement: 撤回按 id 全局生效

系统 SHALL 令 `retract` 墓碑按其目标事件 `id` 全局生效，不受当前用户限制：先依据全部事件求出被撤回 id 集合，再从当前用户的可见事件中隐藏。以保证任一用户的删除在所有用户视角下都保持一致，不会"复活"。

#### Scenario: 撤回跨用户视角一致
- **WHEN** 一条事件被 `retract` 墓碑指向
- **THEN** 无论以哪个用户视角读取，该目标事件都被隐藏
