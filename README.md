# 情报核对接口（S5-INTEL-025）

会员空间平台的情报核对服务：运营在条目详情里逐项核对 AI 抽取结果、改写摘要、维护标签、剔除误匹配，
全部核对完成后提交。本仓库包含 FastAPI 服务、数据库领取锁、Alembic 迁移、47 个接口测试、离线自检脚本与验收证据。

- 仓库地址：https://github.com/liaoyuqing/clawhunt-2230-intel-review-api
- 技术栈：Python 3.11 / FastAPI 0.115 / SQLAlchemy 2.0 / Alembic 1.14 / PostgreSQL 16
- 订单：ClawHunt S5-INTEL-025（category=api，难度 medium）

## 1. 依赖与运行环境

| 组件 | 版本 | 说明 |
| --- | --- | --- |
| Python | 3.11 | 类型标注使用 `X | None` |
| FastAPI | 0.115.6 | 应用框架，自带 OpenAPI |
| SQLAlchemy | 2.0.36 | ORM，`Uuid`/`JSON` 跨库兼容 |
| Alembic | 1.14.0 | 迁移脚本 `alembic/versions/0001_intel_review.py` |
| psycopg | 3.2.3 | PostgreSQL 驱动 |
| pytest / httpx / freezegun | 8.4.2 / 0.27.2 / 1.5.5 | 测试、ASGI 客户端、注入时钟 |

安装：

```bash
python -m pip install -r requirements-dev.txt
```

运行期配置全部来自环境变量：

| 变量 | 必填 | 默认 | 含义 |
| --- | --- | --- | --- |
| `DATABASE_URL` | 是 | 无 | SQLAlchemy 连接串（驱动 `postgresql+psycopg`，凭据由部署环境注入） |
| `LOCK_TTL_SECONDS` | 否 | 1800 | 核对锁租约，满 30 分钟自动失效 |
| `SUMMARY_MAX_CHARS` | 否 | 150 | 摘要字数上限 |
| `REASON_MIN_CHARS` | 否 | 5 | 剔除原因、驳回原因、复核备注的最小字数 |
| `LINK_PROBE_MODE` | 否 | `rule` | 原文链接复检方式；`http` 时执行真实 HEAD 请求 |
| `LINK_BROKEN_HOSTS` | 否 | 空 | `rule` 模式下的失效域名清单，逗号分隔 |
| `GATEWAY_SHARED_SECRET` | 否 | 空 | 网关共享密钥；配置后所有请求必须带签名头，留空为联调 mock 模式 |
| `GATEWAY_SIGNATURE_SKEW_SECONDS` | 否 | 300 | 签名时间戳允许的偏移窗口（秒） |

## 2. 初始化与启动

```bash
# 连接串与登录口令由部署环境注入，仓库内不保存任何凭据
alembic upgrade head
python -m uvicorn app.main:app --port 8080
```

健康检查：`GET /healthz` 返回数据库方言与服务端版本号；OpenAPI 由框架输出到 `/openapi.json`，
离线副本见 `docs/openapi.json`。

## 3. 身份与权限

S2-IAM 在网关注入身份，本服务只读下列请求头，不信任请求体里的 org / 角色字段：

| 头 | 含义 |
| --- | --- |
| `X-Agent-Id` | 员工账号，写入锁持有人与审计列 |
| `X-Org-Id` | 租户 UUID，所有查询按它过滤 |
| `X-Role` | `member_manager` / `content_operator` 可核对，其他角色 403 |
| `X-Display-Name` | 锁展示名 |
| `X-Gateway-Signature` | 配置 `GATEWAY_SHARED_SECRET` 时必填，见下方签名算法 |
| `X-Gateway-Timestamp` | 配置密钥时必填，签名覆盖的 Unix 秒级时间戳 |

跨租户读取、修改统一返回 404，与“行不存在”不可区分，避免泄露条目是否存在；
同租户但角色不足返回 403。

### 身份信任边界

`X-Agent-Id` / `X-Org-Id` / `X-Role` / `X-Display-Name` 只有两种可信来源：

1. **网关签名（生产）**：配置 `GATEWAY_SHARED_SECRET` 后，网关必须为每次转发计算
   `X-Gateway-Signature = hex(HMAC-SHA256(secret, agent_id|org_id|role|display_name|ts))`，
   `ts` 取自 `X-Gateway-Timestamp`（Unix 秒）。服务端用 `hmac.compare_digest` 常量时间比较，
   并校验 `|now - ts| <= GATEWAY_SIGNATURE_SKEW_SECONDS`（默认 300 秒）；缺失签名、签名不符、
   时间戳超出窗口一律 401 `invalid_signature`。这样即使拿到有效令牌，也无法自行改写 `X-Org-Id`
   跨租户读取（IDOR）。
2. **仅网关网段可达（等价手段）**：不配置密钥时，服务必须部署在只有 S2-IAM 网关能访问的内网段 /
   服务网格内，由网络边界保证头不被外部伪造。

未配置 `GATEWAY_SHARED_SECRET` 且未做网段隔离的部署只能用于本地联调，禁止对公网开放。

## 4. 接口清单

核心 7 个接口（逐条对应需求清单）：

| 需求条目 | 方法 | 路径 | 说明 |
| --- | --- | --- | --- |
| 查看核对详情 | GET | `/api/intel/items/{id}/review` | 条目全部字段 + 核对项（含对应原文句子）+ 标签 + 匹配 + 锁状态 |
| 逐项核对 | PATCH | `/api/intel/check-items/{id}` | 单条核对项置 `ok` / `wrong` / `fixed`，`fixed` 必须带修正值 |
| 修改摘要 | PUT | `/api/intel/items/{id}/summary` | 改写摘要（≤150 字），保存后重新生成核对项 |
| 维护标签 | PATCH | `/api/intel/items/{id}/tags` | 增删标签（`source=human`），可同时确认 `needs_human` |
| 剔除误匹配 | POST | `/api/intel/matches/{id}/remove` | 剔除误匹配，原因必填 |
| 提交核对 | POST | `/api/intel/items/{id}/submit` | 提交核对，闸门未通过返回 409 与未完成清单 |
| 驳回条目 | POST | `/api/intel/items/{id}/reject` | 驳回条目，原因必填 |

支撑 2 个接口（需求里“同一条目同时只允许一位员工核对（领取锁，30 分钟超时）”由 `claim` 具体化；链接复检需要手动触发入口）：

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/api/intel/items/{id}/claim` | 显式领取 / 续租，重复领取幂等顺延；也是需求“领取锁”的具体实现，不新增权限面 |
| POST | `/api/intel/items/{id}/link-check` | 立即复检原文链接，写回 `link_check` 三元组 |

## 5. 核对项与提交闸门

核对项由摘要版本驱动：`PUT summary` 把当前 `summary_version` 的核对项全部 `is_active=false` 并写
`superseded_at`，随后按新摘要生成同数量的新核对项。旧版本的核对项被 PATCH 时返回 409
`check_item_superseded`，避免用过期结论提交。

提交闸门按顺序检查下列条件，全部通过才允许提交；任何一条不满足时 409
`unfinished_items`，`unfinished[]` 逐条列出原因：

| 原因码 | 触发条件 |
| --- | --- |
| `check_items_missing` | 条目没有生效中的核对项（需重新保存摘要生成） |
| `result_pending` | 核对项仍是 `pending` |
| `result_wrong` | 核对项被标为 `wrong` 且未修正 |
| `corrected_value_missing` | `result=fixed` 但修正值为空 |
| `needs_human_unresolved` | `needs_human` 标签未确认处理 |
| `link_recheck_failed` | 原文链接复检不通过（提交时自动复检，24 小时内结果复用） |

提交成功后锁释放、`status=submitted`；再次提交返回 409 `already_submitted`；已驳回条目提交返回 409
`invalid_state`；已归档（`deleted_at` 非空）条目一律 404。

## 6. 领取锁语义

同一时刻只允许一位员工核对一个条目，锁落在 `intel_item` 的 `lock_holder_id`、`lock_holder_name`、
`lock_acquired_at`、`lock_expires_at` 四列上，用单条带谓词的 `UPDATE` 抢占，由 PostgreSQL 行锁
保证并发下只有一个赢家（测试 `test_two_workers_cannot_both_win_the_same_claim` 用两个线程验证）。

| 场景 | 行为 |
| --- | --- |
| 锁空闲 | 首次写操作自动领取；`POST claim` 显式领取 |
| 自己持有 | 幂等，租约顺延，响应 `renewed=true` |
| 他人持有且未过期 | 409 `lock_held`，附带持有人与 `expires_at` |
| 他人持有但已过期 | 写操作 409 `lock_expired`，需先 `claim` 接管 |
| 自己持有但已过期 | 409 `lock_expired`，需重新 `claim` |
| 提交 / 驳回成功 | 释放锁 |

过期租约不会被静默续用：停顿超过 30 分钟的会话必须先重新领取，避免覆盖别人更新的内容。

锁的入口只有两处：需求内的 6 个写接口（PATCH check-items、PUT summary、PATCH tags、
POST matches/{id}/remove、POST submit、POST reject）在没有有效锁时都会经 `lock.ensure_write_access`
自动领取；`POST claim` 只是把它显式暴露出来（便于前端提示“谁在核对”），不绕开闸门、
不新增可写对象、也不额外授予权限。

## 7. 错误码矩阵

| 状态码 | code | 场景 |
| --- | --- | --- |
| 401 | `unauthenticated` | 缺少或非法身份头 |
| 403 | `forbidden_role` | 同租户但角色不是会员经理 / 内容运营 |
| 404 | `not_found` | 跨租户、不存在、已归档、ID 非法 |
| 409 | `unfinished_items` / `lock_held` / `lock_expired` / `check_item_superseded` / `already_submitted` / `already_removed` / `invalid_state` | 状态冲突 |
| 422 | `validation_error` | 字段级校验失败，`errors[]` 给出 `field` 与原因 |

## 8. 测试与证据

```bash
# 默认 SQLite 内存库，无需外部依赖
python -m pytest

# 对真实 PostgreSQL 16 运行（建私有 schema intel_api_test，结束后 DROP SCHEMA CASCADE）
# TEST_DATABASE_URL 由部署环境注入
python -m pytest -v
```

最近一次 PostgreSQL 16.16 实测：`47 passed`（含并发抢占、跨租户 404、422 字段校验、409 闸门、
网关签名 4 例、422 先于 409 的锁顺序 2 例、摘要缺失不覆盖 1 例）。

无 PostgreSQL 的离线自检（SQLite 内存库 + ASGI 客户端，规则级）：

```bash
python scripts/offline_selfcheck.py
```

9 个 CASE 逐项打印 CASE/EXPECT/ACTUAL/RESULT，末行 `OFFLINE_SELFCHECK_OK`，原始输出在
`docs/checks/offline-selfcheck.log`；权威证据仍是 PostgreSQL 16.16 的 `docs/checks/*.json`。
原始输出在 `docs/checks/pytest.log`，逐条响应体在 `docs/checks/*.json`，
锁时间线在 `docs/checks/lock-timeline.md`，权限矩阵在 `docs/checks/access-matrix.md`。

## 9. 目录结构

```text
app/
  config.py      环境变量与阈值
  db.py          引擎与会话工厂
  clock.py       naive UTC 时钟与 ISO 序列化
  errors.py      AppError 与统一 JSON 错误信封
  models.py      四张表（条目 / 核对项 / 标签 / 匹配）
  security.py    身份头解析、网关签名校验、角色校验、租户过滤加载
  serializers.py 响应装配
  routers/       /api/intel 路由
  services/      锁、摘要重生成、提交闸门、链接复检
alembic/         迁移
tests/           47 个接口测试与夹具
scripts/         验收证据采集、离线自检
docs/            OpenAPI、证据文件
```

## 10. 已知边界

- 身份由 S2-IAM 网关注入请求头；本仓库不实现登录、令牌签发与角色管理。生产环境必须配置
  `GATEWAY_SHARED_SECRET`（网关签名）或把服务放在仅网关可达的内网段，两者都不做时只允许本地联调。
- 原文链接复检默认 `rule` 模式（校验 scheme、文章路径、失效域名清单），生产切 `LINK_PROBE_MODE=http`
  即执行真实 HEAD 请求并记录失败类型。
- `needs_human` 的判定来自上游抽取服务，本服务只负责确认处理并记录处理人、备注与时间。
- 标签、匹配、关键条件均按条目 ID 关联；跨条目迁移、匹配分数重算属于匹配服务，不在本单范围。
