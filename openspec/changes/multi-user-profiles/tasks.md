# Tasks

## 1. 数据层：事件归属与新事件类型（bp-data-log）

- [x] 1.1 在 `app/core/events.py` 将 `CURRENT_SCHEMA` 升为 2，新增 `make_user`（新建/改名/软删除）与 `make_catalog`（整份目录快照）构造函数，并在 `validate_event` 中校验 `user`/`catalog` 两类事件；运行 `pytest tests/test_logstore.py -q` 确认事件构造与校验单测通过
- [x] 1.2 在 `app/core/logstore.py` 实现按用户过滤读取：先以全部原始事件求 `retract` 目标集合（全局生效），再剔除不属于当前用户的数据事件；新增读取全部 `user`/`catalog`/旧 `checkin_item` 的 `meta_events` 通道；单测覆盖"撤回落在他用户 id 仍隐藏""他人事件不可见"
- [x] 1.3 改造 `app/__init__.py` 的 `Store`：新增请求作用域 `current_user` 解析（读 `user` 查询参数，缺失/未知 → `me`；无请求上下文回退 `me`）；`read()` 按当前用户、`append()` 强制写 `user=current_user`、新增 `meta_events()`；单测覆盖直连 `store.append`（无上下文）落 `me`、带请求时落当前用户

## 2. 身份与花名册（user-profiles 服务端）

- [x] 2.1 新增身份/花名册逻辑：由 `meta_events()` 推导花名册（隐式内置"我" + `user` 事件按 `(ts,id)` 取最新、过滤软删除）与指定用户当前目录；单测覆盖默认只有"我"、改名取最新、软删除隐藏、`(ts,id)` 决胜
- [x] 2.2 新增用户接口蓝图：`GET /api/users`、`POST /api/users`、`POST /api/users/<id>/rename`、`DELETE /api/users/<id>`；校验非空、≤20 字符、活动用户内唯一、保护 `me`、只读模式拒绝；集成测试覆盖各状态码与错误提示
- [x] 2.3 新建用户时追加内置默认 12 项的 `catalog` 事件副本（不复制"我"的私有项）；单测断言新用户目录为默认 12 项且与"我"目录互不影响

## 3. 打卡目录按用户（daily-checkin）

- [x] 3.1 将 `app/modules/checkin` 的目录来源由项目根 `config.json checkin_items` 改为当前用户最新的 `catalog` 事件；增删项改为追加 `catalog` 快照事件；`checkin_weights`/`checkin_streak_bonus` 保持全局共用读取；单测覆盖按用户独立增删、历史标签仍可解析
- [x] 3.2 令基础分、连续达标、历史分值、日历仅依据当前用户的 `habit` 事件计算；单测覆盖"A 有打卡、B 全空"时 B 分值与连续天数为 0

## 4. 读取隔离接入各数据模块

- [x] 4.1 `app/modules/data_log` 的读取与删除改为经 `Store` 按当前用户作用域（删除只允许命中当前用户可见事件）；单测断言 B 看不到 A 的读数、A 的删除在 B 视角一致
- [x] 4.2 `app/modules/analysis` 的分析与按天钻取只用当前用户事件；单测断言 A 有读数、B 空时 B 分析为空
- [x] 4.3 `app/modules/checkin` 的 `GET /api/checkin`、`history`、`calendar`、`note` 全部按当前用户作用域；单测覆盖切换用户后各端点数据互不可见
- [x] 4.4 增加跨用户隔离集成测试：同一数据文件下 A 录入读数/打卡/备注，切到 B 各端点均为空且可独立记录，切回 A 数据完好

## 5. 迁移与版本兼容

- [x] 5.1 读取端对 `schema<2` 事件升版且缺 `user` 归 `me`；单测断言升级前的历史读数与打卡可在"我"名下正常展示
- [x] 5.2 实现幂等目录迁移（惰性回退方案）：`me` 无 `catalog` 事件时读取端回退旧 `config.json checkin_items`（缺失用内置默认），首次增删目录时将其整体快照为一条 `catalog` 事件；重复读取/多次增删不产生重复默认项；将 `config.json` 的 `checkin_items` 标记废弃。此方案避免应用启动写副作用与既有测试回归
- [x] 5.3 验证 schema 升版只读：构造 `schema>2` 的日志，断言 `readonly` 为真、写接口返回 409"请先升级"
- [x] 5.4 更新 `README.md` 数据模型章节：新增 `user` 归属、`user`/`catalog` 事件、按用户隔离、目录迁移与 schema 升版说明；核对文档描述与代码一致

## 6. 前端：顶栏用户切换

- [x] 6.1 在 `templates/index.html` 的 `.topbar` 增加右侧用户容器，在 `static/css/app.css` 增加切换按钮与弹层样式；浏览器确认按钮位于右上角并显示当前用户名
- [x] 6.2 在 `static/js/app.js` 引入 `currentUser`（`localStorage` 键 `steadybp.currentUser`），改造 `apiGet/apiPost/apiDelete` 统一附加 `user`；实现花名册弹层：切换、输入回车新建并切换；浏览器验证新建后立即切到空视图
- [x] 6.3 实现改名与软删除交互（"我"不可改/删、删除当前用户回退"我"），切换后清除并重渲染当前视图（重建前 dispose ECharts），加载时当前用户失效回退"我"；浏览器验证无残留旧用户数据
- [x] 6.4 浏览器走查黄金路径与边界：新建→记录→切换→切回；重名/空名/超长名被拒；改名即时反映；删除保留历史并可切回"我"

## 7. 同步（log-sync）

- [x] 7.1 确认 `user`/`catalog` 事件走现有按 id 并集合并与冲突裁决、`user` 字段写回不丢；在 `tests/test_sync.py` 增加断言
- [x] 7.2 验证全员单仓库：同步接口不因当前用户改变目标仓库，花名册/目录事件随记录一并推送；更新同步相关说明（如 README）与实现一致

## 8. 集成验证

- [x] 8.1 端到端集成测试（Flask test client）：创建两个用户、各自记录互不可见、改名、软删除保留数据、模拟同步往返并集后隔离仍成立
- [x] 8.2 运行完整测试套件 `python -m pytest tests -q`，确认既有测试（不带 user）默认落"我"仍全绿、无回归

## Workflow follow-up

- 评审通过后归档该 change（`openspec archive`）。
- 归档后核对主 spec 已并入 `user-profiles` 并更新 `bp-data-log`/`daily-checkin`/`log-sync`。
