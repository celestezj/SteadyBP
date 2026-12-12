# Spec Delta

## ADDED Requirements

### Requirement: 全员共用单一数据仓库

系统 MUST 令所有用户共用同一私有数据仓库与同一事件日志；MUST NOT 为不同用户拆分数据仓库或允许按用户切换仓库。用户花名册与打卡目录事件（`user`、`catalog`）MUST 作为普通事件进入同一日志随同步传输。同步页配置的仓库地址对所有用户一致生效。

#### Scenario: 任一用户同步同一仓库
- **WHEN** 以任意当前用户点击同步
- **THEN** 操作的是同一个 `data/` 私有仓库与同一份 `bp-log.jsonl`，与当前用户无关

#### Scenario: 切换用户不换仓库
- **WHEN** 在花名册中切换当前用户
- **THEN** 同步目标仓库地址保持不变

#### Scenario: 档案与目录事件随同步
- **WHEN** 执行同步
- **THEN** `user` 与 `catalog` 事件同记录事件一起被并集合并并推送

### Requirement: 用户与目录事件并入集合并

`user` 与 `catalog` 事件 MUST 参与现有的按事件 `id` 并集合并与冲突裁决。属于同一 `user_id` 的多条事件 MUST 全部保留进入并集（其有效状态由读取端按 `(ts, id)` 决胜），同步层 MUST NOT 因它们指向同一用户而合并或丢弃。

#### Scenario: 双向新增全部保留
- **WHEN** 本地与远端各自新增了不同 id 的 `user` 或 `catalog` 事件
- **THEN** 并集结果同时包含两边事件，且无重复

#### Scenario: 同一用户多版本并存
- **WHEN** 两台设备对同一 `user_id` 各自产生了改名事件
- **THEN** 两条事件都进入并集保留，读取端按 `(ts, id)` 取最新一条作为显示名
