# 权限与跨租户矩阵

身份由请求头注入（`X-Agent-Id` / `X-Org-Id` / `X-Role`），所有业务查询都带 `org_id` 谓词。
下表每一行都有对应的接口测试断言状态码与响应体。

| 操作 | 同租户 · 会员经理 / 内容运营 | 同租户 · 其他角色 | 跨租户 | 不存在 / 已归档 / ID 非法 |
| --- | --- | --- | --- | --- |
| `GET /items/{id}/review` | 200 | 403 `forbidden_role` | 404 `not_found` | 404 `not_found` |
| `POST /items/{id}/claim` | 200 / 409 `lock_held` | 403 | 404 | 404 |
| `PATCH /check-items/{id}` | 200 / 409 / 422 | 403 | 404 | 404 |
| `PUT /items/{id}/summary` | 200 / 409 / 422 | 403 | 404 | 404 |
| `PATCH /items/{id}/tags` | 200 / 409 / 422 | 403 | 404 | 404 |
| `POST /matches/{id}/remove` | 200 / 409 / 422 | 403 | 404 | 404 |
| `POST /items/{id}/submit` | 200 / 409 | 403 | 404 | 404 |
| `POST /items/{id}/reject` | 200 / 409 / 422 | 403 | 404 | 404 |
| `POST /items/{id}/link-check` | 200 | 403 | 404 | 404 |

覆盖这些断言的测试：

- `tests/test_cross_org.py::test_cross_org_read_returns_404_without_any_field`：404 响应体不含标题、摘要，响应文本不含条目标题。
- `tests/test_cross_org.py::test_cross_org_check_item_patch_returns_404`：跨租户改核对项同样 404。
- `tests/test_cross_org.py::test_cross_org_match_removal_returns_404`：跨租户剔除匹配 404。
- `tests/test_cross_org.py::test_same_org_without_review_role_gets_403_not_404`：同租户角色不足 403，与 404 明确区分。
- `tests/test_cross_org.py::test_missing_item_in_own_org_is_also_404`：不存在的 UUID 与非法 ID 都是 404。
- `tests/test_lock.py::test_claim_of_another_org_item_is_404`：跨租户领取 404。
- `tests/test_lock.py::test_non_reviewer_role_cannot_claim`：无核对角色 403。

设计说明：404 而不是 403，是为了让调用方无法通过状态码探测别的租户里是否存在某个条目 ID。
