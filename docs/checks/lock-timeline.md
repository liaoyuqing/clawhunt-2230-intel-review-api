# 领取锁时间线（PostgreSQL 16.16 实测）

来源：`scripts/capture_evidence.py` 在注入时钟（freezegun）下调用真实 HTTP 接口，
原始记录见 `docs/checks/lock-timeline.json`，409 响应体见 `docs/checks/lock-409.json`。
锁字段：`intel_item.lock_holder_id`、`lock_holder_name`、`lock_acquired_at`、`lock_expires_at`，租约 1800 秒。

| 时钟（UTC） | 员工 | 动作 | 状态码 | 结果 |
| --- | --- | --- | --- | --- |
| 10:00:00 | emp-a | POST claim | 200 | `expires_at=10:30:00Z`，`renewed=true`（此前 PATCH 核对项已自动持锁，这次是续租） |
| 10:00:00 | emp-b | POST claim | 409 | `lock_held`，`holder.agent_id=emp-a`，`expires_at=10:30:00Z` |
| 10:20:00 | emp-a | POST claim | 200 | `expires_at=10:50:00Z`，`renewed=true`，租约顺延 30 分钟 |
| 10:51:00 | emp-b | POST claim | 200 | `expires_at=11:21:00Z`，`renewed=false`，上一租约 10:50 已过期，接管成功 |

断言要点：

1. 租约未过期时，第二位员工的领取请求返回 409 且带出持有人与到期时间（`tests/test_lock.py::test_second_employee_is_rejected_while_the_lock_is_held`）。
2. 同一员工重复领取是幂等续租，`renewed=true`，`acquired_at` 保持首次领取时间（`tests/test_lock.py::test_same_employee_reclaim_renews_the_lease`）。
3. 过期后由他人接管成功；原持有人停顿超时后再次写入返回 409 `lock_expired`，必须重新领取（`tests/test_lock.py::test_previous_holder_cannot_write_after_the_lease_expires`）。
4. 抢占由单条带谓词的 `UPDATE` 完成，并发下只有一个赢家：`tests/test_lock.py::test_two_workers_cannot_both_win_the_same_claim` 用两个线程、两个数据库会话、`threading.Barrier` 同时抢占，结果恰好 1 胜 1 败（`lock_held`）。
5. 提交成功与驳回成功都会释放锁（`tests/test_submit_gate.py::test_submit_succeeds_when_every_item_is_ok` 断言 `lock_released=true`）。

为什么过期锁不被静默续用：停顿 30 分钟以上的会话可能基于旧摘要工作，强制重新领取可以避免用过期结论覆盖别人的修改；
与摘要重生成时的 `check_item_superseded` 一起，构成“旧结论不能提交”的两道防线。
