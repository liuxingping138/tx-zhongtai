# tx-zhongtai 全方位 Bug 审查报告（Swarm 交叉核验版）

- **审查日期**：2026-12-04
- **审查方式**：5 路只读专项审查员（`core`、`business`、`ai`、`frontend`、`infra`）并行排查 + 独立核验员 (`verifier`) 逐条源码复核
- **仓库状态**：纯只读审查，未改动任何业务代码

> **复核（2026-12-03，基于 `99478bb3`）**：已逐条对照源码复核，最终定级与处理建议见文末[《复核结论与处理建议》](#复核结论与处理建议)。
> 复核后：High 2、Medium 8、Low 35、不成立 2。下文原始报告保留原定级，不再改动。

## 总览

| 严重级别 | 数量 | 说明 |
|---|---:|---|
| **Critical** | 0 | 未发现可直接远程接管或全库沦陷的致命漏洞 |
| **High** | **13** | 事务/死锁崩溃、数据静默丢失、跨账号敏感泄露、计费后失败、部署/恢复必败 |
| **Medium** | **18** | 并发竞态、长事务持锁调外部 HTTP、边界 500、安全/鉴权缺口、开发/网关配置缺陷 |
| **Low** | **16** | 边界异常未转义、资源释放遗漏、次要校验与脚本健壮性问题 |
| **合计** | **47** | 另剔除误报 1 项，严重级别下调校准 2 项 |

**已运行的静态与契约基线检查（全部通过）**：
- `scripts/scan_scope.py` + `test_scan_scope.py`
- `scripts/check_code_rules.py` + `test_check_code_rules.py`
- `scripts/check_contracts.py` + `test_check_contracts.py`
- `scripts/test_migrate_check.sh`
- `scripts/check_openapi.sh`

---

## High（13 项）

### H1. `[policy-service]` `batch_adopt` 在 `begin_nested()` 内调用 `session.commit()` 导致 `InvalidRequestError` (HTTP 500)
- **文件**：
  - `services/policy-service/app/policy/application/scenario_batch.py:24,52-58`
  - `services/policy-service/app/policy/application/scenario_decisions.py:113-127`
- **根因与触发**：`_each()` 对每条记录使用 `session.begin_nested()` 包裹并调用 `adopt(..., name="")`。当候选记录曾因先前失败保留了非空 `adopted_name`（且 `_written_before()` 为 `False`）时，`previous != wanted` 分支会在 savepoint 上下文内直接执行 `await session.commit()`，随后 `_locked()` 抛出 SQLAlchemy `InvalidRequestError`（未被 `except ApiError` 捕获）。
- **影响**：整批 `batch-adopt` 返回 HTTP 500 中断，同时前半批已处理项被提前提交。

### H2. `[policy-service]` `interpreting._codes()` 未分片直发 POST，超过 `codebook-service` 5,000 条上限
- **文件**：
  - `services/policy-service/app/aitag/application/interpreting.py:65-78`
  - `services/codebook-service/app/api/internal.py:70`
- **根因与触发**：将所有非新增解读行不做去重和分批，一次性 `POST /internal/v1/scenarios/lookup`；但 `codebook-service` 强校验 `ScenarioItems.items = Field(max_length=5000)`。超过 5,000 行会直接返回 422（或触发 30s 超时）。
- **影响**：在整批 LLM 调用**已产生计费之后**导致 `interpret_step` 失败，结果丢失且浪费 Token 费用。

### H3. `[policy-service]` 未分片的 `IN (...)` 查询超过 PostgreSQL/asyncpg 32,767 参数上限
- **文件**：
  - `services/policy-service/app/aitag/repositories/tagging.py:215-218`
  - `services/policy-service/app/crawlconfig/repositories/sources.py:36,69,84,94`
- **根因与触发**：`taken_relation_keys()` 以及 `crawlconfig/repositories/sources.py`（`site_rows`、`apply_rule_dates`、`count_known`、`taken_internal_ids`）直接将全量集合传入 `.in_(...)`。超过 32,767 个绑定参数时抛出 `asyncpg.exceptions.InterfaceError`。
- **影响**：LLM 计费完成后 `_save_interpretations` 回滚；规则数超过阈值后每日 `crawler_config` 同步永久失败。

### H4. `[codebook-service]` 部分列 Excel 导入静默清空已有政策类型的 `seq_no` 和 `definition`
- **文件**：
  - `services/codebook-service/app/application/policy_types.py:152,184-191`
- **根因与触发**：使用 `parse_sheet_async`（缺失列默认填充 `""`），但仅对 `priority` 做了 `keep_priority` 保护。导入仅含部分列（如 `政策类型` + `优先级`）的 Excel 时，会将已匹配记录的 `seq_no` 和 `definition` 覆写为空字符串。
- **影响**：部分列导入导致生产码表字段静默丢失。

### H5. `[ai-service]` 幂等 `pipeline-runs` 并发重试在共享目录 `runs/<run_id>/` 上产生竞态与误删
- **文件**：
  - `services/ai-service/app/application/pipeline_runs.py:181-206,233-248`
- **根因与触发**：在数据库插入之前就向 `storage.run_dir(run_id)` 写入 `rows.json`/`code.txt` 并追加复用结果，且无 per-`run_id` 锁或临时 staging 目录。若携带同一 `client_run_id=X` 的并发重试在 196-201 行取消或报错，`except BaseException:` 会执行 `_cleanup_run_dir(X)`（`shutil.rmtree`），直接删除请求 1 已提交/运行中的任务文件；并发 `_reuse_answers` 也会与 `ai-worker` 交错写入。
- **影响**：删除正在排队或运行的批处理文件，或损坏原始 CSV / outcomes 索引。

### H6. `[ai-service]` `batch_run_all.run_all` 与 `batch_runs.retry_run` 存在 AB-BA 锁顺序死锁
- **文件**：
  - `services/ai-service/app/application/batch_run_all.py:55-78`
  - `services/ai-service/app/application/batch_runs.py:245-248`
- **根因与触发**：`retry_run` 按 `ai_prompt_templates` -> `ai_batch_runs` 顺序加锁，而 `run_all` 按 `ai_batch_runs`（71 行）-> `ai_prompt_templates`（59 行）加锁。同一任务并发触发 `run-all` 与 `retry` 会在 PostgreSQL 中发生死锁。
- **影响**：抛出 `DeadlockDetectedError` 返回 HTTP 500（且 `run_all` 持双锁期间还执行了 Excel 解析与文件拷贝）。

### H7. `[ai-service]` `sample_runs.start`/`retry`/`stop` 在持有 `FOR UPDATE` 锁的未提交写事务中调用 `reconcile_stale()`
- **文件**：
  - `services/ai-service/app/application/sample_runs.py:56,114,161-163,202-203,237-238`
  - `services/ai-service/app/application/batch_runs.py:167-175`
- **根因与触发**：`start()`/`retry()`/`stop()` 持有 `ai_prompt_templates`/`ai_batch_runs` 行锁并修改数据后，直接调用 `view()`，而 `view()` 会执行 `reconcile_stale()`（更新过期 `ai_batch_runs` 并调用 `session.commit()`）。
- **影响**：存在过期任务时触发 AB-BA 死锁返回 HTTP 500，同时在中途提前提交事务破坏原子性。

### H8. `[iam-service]` Outbox 投递未捕获非 HTTP 异常导致毒丸阻塞；租约 (30s) 小于最坏批次耗时 (100s)
- **文件**：
  - `services/iam-service/app/application/outbox_delivery.py:50-87`
  - `services/iam-service/app/core/config.py:72,74`
- **根因与触发**：`_deliver_one()` 在 `try/except` 外调用 `map_outbox_to_ingest()`，且仅捕获 `httpx.HTTPError`。任何非 HTTP 异常都会中止 `claim_and_deliver()` 且不调用 `_mark_failure()`，记录停留在 `delivering` 状态并在队头无限重试。此外，单批最多 20 条串行 5s 超时请求（最坏 100s）远超 30s 租约。
- **影响**：单条异常事件永久卡死 IAM 审计投递；审计服务变慢时触发租约过期与重复投递。

### H9. `[frontend]` 全局单例 `importResultUi` 缓存用户导入初始密码 `.xlsx` Blob 且登出时不清理
- **文件**：
  - `frontend/src/api/excelImport.ts:19,25-30,105-116`
  - `frontend/src/components/ExcelImportResult.vue:5-56`
  - `frontend/src/App.vue:9`
- **根因与触发**：模块级单例 `importResultUi` 保存包含新建用户明文初始密码的 `report_blob`，且在登出 / `onAccessTokenChange('')` 时从未重置清空。
- **影响**：共享浏览器场景下，若未手动关闭弹窗即登出，下一个登录账号可直接看到并下载前任管理员导入的用户初始明文密码。

### H10. `[frontend]` 未保存表单路由守卫 `onBeforeRouteLeave` 拦截 401 强制登出 / 主动登出跳转
- **文件**：
  - `frontend/src/composables/useUnsavedForm.ts:23-36,54`
  - `frontend/src/main.ts:34-48`
  - `frontend/src/api/http.ts:154-159,164`
  - `frontend/src/layouts/UserAccountMenu.vue:26-34`
- **根因与触发**：`onBeforeRouteLeave` 在 `saving` 为 `true` 时无条件阻止路由离开、在 `dirty` 为 `true` 时弹窗确认，未对跳转 `login` 或 `!auth.isAuthenticated` 豁免。保存请求返回 401 时，`unauthorizedHandler()` 在 `saving` 仍为 `true` 期间调用 `router.replace('login')`，被守卫拦截且 `signingOut = true` 卡死。
- **影响**：会话失效后用户滞留在受保护页面（`auth` store 已清空），必须手动刷新页面才能回到登录页。

### H11. `[infra/scripts]` `make p6-restore` 在 `scripts/verify_restore_p6.py` 中必然失败
- **文件**：
  - `scripts/verify_restore_p6.py:44-64`
  - `services/*/Dockerfile`（如 `services/iam-service/Dockerfile:20-22,49`、`services/audit-service/Dockerfile:19-21,48`）
  - `scripts/restore.sh:87`
  - `deploy/compose/scripts/secure-audit-db.sh:11-36`
- **根因与触发**：
  1. 各服务容器以非 root `appuser` 运行且 `/srv` 属主为 `root`，脚本不带 `-u 0` 直接向 `/srv/services/<service>/migrations/versions/review_restore_probe.py` 写文件，6 个服务全部抛出 `PermissionError`。
  2. 即使以 root 写入，`restore.sh:87` 刚通过 `secure-audit-db.sh` 将 `audit_db` 的 `alembic_version` 属主收归超级用户，随后脚本又以 `audit_app` 对 `audit-service` 执行 `alembic upgrade head` 修改表结构，必然报 `InsufficientPrivilegeError`。
- **影响**：`make p6-restore` 恢复验收流程完全不可用。

### H12. `[infra/scripts]` `scripts/sync-to-server.sh` 依赖 macOS `openrsync` 会静默忽略的 `--chmod`
- **文件**：
  - `scripts/sync-to-server.sh:24-25`
  - `scripts/p6-on-server.sh:19`
- **根因与触发**：脚本依赖 `rsync --chmod=u+rwX,go+rX` 补齐 `0600` 文件权限，但 macOS 自带 `/usr/bin/rsync`（`openrsync`）会静默忽略 `--chmod`，且脚本未在同步前执行 `git ls-files -z | xargs -0 chmod a+r`。
- **影响**：在 macOS 上直接执行同步脚本时，任何 `0600` 跟踪文件原样同步到服务器，导致重建后的非 root `appuser` 容器因 `PermissionError` 循环重启。

### H13. `[infra/compose]` P6 环境 `thinktank-service` -> `codebook-service` 内部密钥不匹配导致静默 401 降级
- **文件**：
  - `deploy/compose/docker-compose.p6.yml:59-63,107-113`
  - `deploy/compose/docker-compose.yml:193`
  - `deploy/compose/p6.env.example`
  - `services/thinktank-service/app/common/codebook_client.py:183-200`
- **根因与触发**：`docker-compose.p6.yml` 将 `THINKTANK_CODEBOOK_SERVICE_SECRET` 设为 `p6-only-change-me-internal`，但 `codebook-service` 未覆盖 `CODEBOOK_INTERNAL_CALLER_SECRETS`（回退为 `dev-only-change-me-internal`）。每次调用均返回 401，被 `codebook_client.py` 捕获后静默降级为 `DEFAULT_THINKTANK_DICTS`。
- **影响**：P6 验收从未真实走通 `thinktank -> codebook` 实时字典同步，掩盖潜在契约回归。

---

## Medium（18 项）

1. **`[audit-service]` 缺失 `RequestBodyLimitMiddleware`** *(由 High 下调校准)*
   - **文件**：`services/audit-service/app/main.py:41-73`、`deploy/gateway/dynamic.yml:22-27,109-111`
   - **说明**：唯一未挂 `RequestBodyLimitMiddleware` 的服务；外部流量虽受 Traefik 约 20.25 MB 限制，但无文件上传且在鉴权前解析 JSON，内部直连无任何体积限制。
2. **`[audit-service]` 概览 `module_key` 过滤未转义 SQL `LIKE` 通配符**
   - **文件**：`services/audit-service/app/repositories/visits.py:122-125,215-220`、`services/audit-service/app/api/overview.py:70,91,114,136`
   - **说明**：`_module_condition()` 使用 `.like(f"{module_key}.%")` 且未转义或白名单校验；传入 `module_key=%` 会导致当期计数为 0 而 `period_totals()` 匹配所有含点号模块，破坏环比指标。
3. **`[audit-service]` 概览接口边界日期触发未捕获 `OverflowError` (HTTP 500)**
   - **文件**：`services/audit-service/app/domain/overview.py:112-113,145-165`、`services/audit-service/app/api/overview.py:66-85,109-127,132-158`
   - **说明**：`date_to=9999-12-31`（`+1 天`）或 `date_from=0001-01-01`（`+08:00 -> UTC`）导致 `OverflowError` 直接返回 500。
4. **`[iam-service]` `/internal/v1/authenticate` 遗漏 `must_change_password` 校验**
   - **文件**：`services/iam-service/app/api/internal.py:60-77`、`services/audit-service/app/api/overview.py:41-47`
   - **说明**：与 `require_authenticated` 及 `/internal/v1/authorize` 不一致，强制改密受限会话仍可通过该接口调用 `POST /api/v1/audit/visits`。
5. **`[iam-service]` `iam.role.protect_denied` 未在 `event_map.py` 映射**
   - **文件**：`services/iam-service/app/application/role_admin.py:170-178`、`services/iam-service/app/application/event_map.py:10-47,74-76`
   - **说明**：回落至 `module_code="iam"`，导致角色保护拒绝事件在审计按 `system`/`system.roles` 筛选时不可见。
6. **`[ai-service]` 试跑接口在未保存 Prompt (`prompt_id=None`) 时忽略 `code_table` 且跳过 `@【上传码表】` 替换与校验**
   - **文件**：`services/ai-service/app/application/asking.py:130-153`
   - **说明**：`if prompt_id and template_variables(text):` 条件导致未保存模板直接将字面量 `@【上传码表】` 发送给 LLM。
7. **`[ai / policy / thinktank]` 持有 PostgreSQL `SELECT ... FOR UPDATE` 行锁期间等待对外 `codebook-service` HTTP 调用**
   - **文件**：
     - `services/ai-service/app/application/sample_runs.py:56,72`、`services/ai-service/app/application/releases.py:40,74,82`
     - `services/policy-service/app/policy/application/interpretations.py:243,255`、`services/policy-service/app/policy/application/scenario_decisions.py:105,158,233`
     - `services/thinktank-service/app/knowledge/application/knowledge_write.py:144-155`
   - **说明**：持行锁期间等待 2s-30s 超时的外部 HTTP 调用，下游抖动时会阻塞并发编辑并耗尽数据库连接池。
8. **`[ai-service]` `failed.csv` 非原子原地覆写 + `path_response()` `Content-Length` TOCTOU 竞态**
   - **文件**：`services/ai-service/app/application/batch_output.py:288-299`、`services/ai-service/app/api/schemas.py:134-160`
   - **说明**：`write_failed()` 原地截断写入，而 `path_response()` 先 stat 再 open，并发重试期间下载会出现截断或 HTTP `Content-Length` 不匹配错误。
9. **`[ai-service]` Worker 停机或租约丢失取消任务时丢失在途 LLM 调用的费用/Token 计费**
   - **文件**：`services/ai-service/app/application/row_asking.py:26-78`、`services/ai-service/app/application/batch_execute.py:381-384`、`services/ai-service/app/worker/runner.py:106-113`
   - **说明**：`asyncio.CancelledError` 展开 `call_model_once()` 时未记录已消耗 Token，导致 `ai_batch_runs`/`ai_run_costs` 与 `cost_limit` 少计。
10. **`[thinktank-service]` 报告/建议书上传在 `sanitize_title()` 之前校验 `raw_title` 导致持久化空标题**
    - **文件**：`services/thinktank-service/app/library/application/library_write.py:133-136`
    - **说明**：传入 `"."`/`".."` 或控制字符时清洗后为空字符串，持久化空 `report_name`/`proposal_name` 并产生畸形下载文件名 `".pdf"`。
11. **`[thinktank-service]` Office 预览转换未捕获 `OSError` 破坏摘要降级**
    - **文件**：`services/thinktank-service/app/core/office_preview.py:126-141`
    - **说明**：`_run_soffice()` 与 `preview_cache.mark_failed()` 位于 `try ... except OSError` 之外，磁盘满 (`ENOSPC`) 或进程拉起失败直接报 500 而未降级摘要预览。
12. **`[frontend]` `auth.bootstrap()` 未对并发调用去重**
    - **文件**：`frontend/src/stores/auth.ts:87-91,105-115`、`frontend/src/router/index.ts:49-57`
    - **说明**：`this.restoring` 为 `true` 时直接返回而非 `await` 在途 Promise，并发初始导航会误跳 `/login`；503 时触发重复鉴权并丢失 `query.redirect`。
13. **`[frontend]` `IpWhitelistFormDialog` 与 `DepartmentFormDialog` 远程用户搜索无序号与防抖保护**
    - **文件**：`frontend/src/modules/system/ip-whitelist/IpWhitelistFormDialog.vue:83-93`、`frontend/src/modules/system/departments/DepartmentFormDialog.vue:77-86`
    - **说明**：乱序返回的旧请求会覆盖新下拉选项，并提前关闭 `searching` 状态。
14. **`[frontend]` `TenderStatistics.vue` `loadTotals()` 缺少请求序号导致泄漏并行 3s 轮询链**
    - **文件**：`frontend/src/modules/tender/TenderStatistics.vue:28,83-108`
    - **说明**：轮询在途时点击“刷新总量”会生成多条并行 3s 定时链，旧链句柄丢失导致组件卸载无法清理。
15. **`[infra/compose]` `postgres` 仅挂 `internal: true` 网络 `data` 却声明宿主机 `ports`（Docker 26+ 失效）**
    - **文件**：`deploy/compose/docker-compose.yml:13-15,62-67`
    - **说明**：Docker 26+ 对仅连接 `internal: true` 网络的容器不发布宿主机端口，导致 `make dev-up` 下宿主机/Navicat 无法直连 `POSTGRES_HOST_PORT`。
16. **`[infra/compose]` `TENDER_IAM_SERVICE_SECRET` 在 `.env.example` 与 `docker-compose.yml` 中默认为空**
    - **文件**：`.env.example:52,138`、`deploy/compose/docker-compose.yml:309`
    - **说明**：全新 `make bootstrap && make dev-up` 启动后，所有需要鉴权的 `/api/v1/tender/*` 请求均因内部密钥为空失败。
17. **`[infra/compose]` `postgres` 健康检查 `pg_isready` 未指定 `-h 127.0.0.1` 导致首次 `initdb` 提前报健康**
    - **文件**：`deploy/compose/docker-compose.yml:68-72`
    - **说明**：默认走 Unix socket 探测，在空卷首次初始化 `01-init-databases.sh` 未完成且 TCP 5432 未监听时即标记 healthy，引发下游服务启动竞态。
18. **`[infra/gateway]` `deploy/gateway/dynamic.yml` 所有 `/api/v1/*` 路由遗漏 `secure-headers`**
    - **文件**：`deploy/gateway/dynamic.yml:10-79,84`
    - **说明**：仅 `frontend` 挂载了 `secure-headers`，12 条 API 路由（含 `thinktank-download` 内联预览）在非 HTTPS 部署下缺失 `X-Content-Type-Options: nosniff` 与 `X-Frame-Options: DENY`。

---

## Low（16 项）

1. **`[ai-service]`** `ask_row` 在发起格式重试 LLM 调用前未检查 `stop` 事件（`services/ai-service/app/application/row_asking.py:126-130`）。
2. **`[ai-service]`** `extract_usage()` 未捕获 `ValueError`/`TypeError`，异常字段可导致整批任务失败（`services/ai-service/app/core/llm.py:120-136`）。
3. **`[ai-service]`** `billing._bounds()` 在 `date_to == 9999-12-31` 时抛出未捕获 `OverflowError` 返回 HTTP 500（`services/ai-service/app/application/billing.py:111-118`）。
4. **`[audit-service]`** `NON_BUSINESS_ACTIONS` 漏列 `logout_all` 与 `password_change`，导致业务操作计数虚高（`services/audit-service/app/domain/overview.py:37-47`、`services/iam-service/app/application/event_map.py:16-17`）。
5. **`[iam-service]`** `lifespan` 关闭时未 `dispose()` `side_engine`；`_office_networks()` 未对 IPv4-mapped IPv6 调用 `_unmapped()`（`services/iam-service/app/main.py:37-39`、`services/iam-service/app/domain/networks.py:76-84`）。
6. **`[policy-service]`** 爬虫 MySQL 未配置时 `policy_contents_by_source_ids()` 抛出 `RuntimeError`（HTTP 500 而非 503）（`services/policy-service/app/policy/application/policy_content.py:81-85`、`services/policy-service/app/common/mysql_source.py:53-54`）。
7. **`[policy-service]`** `retag._resolve_tags()` 静默丢弃对应 `BaseTag` 已不存在的孤儿 `Interpretation` ID（`services/policy-service/app/aitag/application/retag.py:86-103`）。
8. **`[policy-service]`** `expand._without_conflicts()` 误拒本可升级为 `CONVERT` 的 `CREATE` 步骤（`services/policy-service/app/crawlconfig/application/expand.py:59-71`）。
9. **`[codebook-service]`** `thinktank_dicts.existing_names` 未分片 `IN (...)`（超 32,767 项报错）及 `scenario_sync.sync` 缺失长度校验（`services/codebook-service/app/repositories/thinktank_dicts.py:51-56`、`services/codebook-service/app/application/scenario_sync.py:145-175`）。
10. **`[thinktank-service]`** 非 dict 类型 `authz_scopes` 回退策略导致下载永久 403；统计导出文件名忽略自定义日期范围（`services/thinktank-service/app/knowledge/api/routes.py:52-62`、`services/thinktank-service/app/common/security.py:102-115`、`services/thinktank-service/app/statistics/api/routes.py:106-112,125-131`）。
11. **`[tender-service]`** `source_reader` 未捕获底层 socket `OSError`，返回 HTTP 500 而非 503（`services/tender-service/app/core/source.py:124-130`）。
12. **`[frontend]`** `useListQuery.restore()` 浅拷贝 `defaults`，数组默认值共享引用（潜在隐患，Element Plus `v-model` 默认替换引用，由 Medium 下调为 Low）（`frontend/src/composables/useListQuery.ts:26-38,118-124`）。
13. **`[frontend]`** `PolicyContent.vue` 未校验 `source_url` 协议（如 `javascript:`）（`frontend/src/modules/policy/shared/PolicyContent.vue:64-70`）。
14. **`[frontend]`** `v-perm` 指令不响应会话内权限变更（当前模板尚未使用）（`frontend/src/permissions/directive.ts:6-20`）。
15. **`[infra/scripts]`** `scripts/gen-jwt-keys.sh` 存在 `chmod 600` 前短窗口暴露，且非 root UID != 1000 生成的密钥容器 `appuser` 不可读（`scripts/gen-jwt-keys.sh:14-20`）。
16. **`[infra/Makefile & scripts]`** `Makefile:353` `smoke` 端口回退无 `pipefail` 不可达；`scripts/restore.sh:79-82` GRANT 未加 `ON_ERROR_STOP=1`；`scripts/lib_guard.sh:15` 显式 dev-DB 分支漏写 `thinktank_db`。

---

## 核验剔除的误报与分级校准

- **已剔除误报**：`policy-auditor` 上报的“TOCTOU 唯一约束冲突返回未处理 HTTP 500 `IntegrityError`”——`packages/platform-common/platform_common/errors.py:197-217` 已注册全局 `IntegrityError` 处理器，将 PostgreSQL `UNIQUE_VIOLATION` (`23505`) 转为 HTTP 409 `ErrorCode.DUPLICATE`。
- **分级校准**：
  - `audit-service` 缺失 `RequestBodyLimitMiddleware`：`High` -> `Medium`（外部已有 Traefik `request-limit` 保护）。
  - `useListQuery.restore()` 浅拷贝：`Medium` -> `Low`（当前调用方未原地 mutate 数组，属潜在风险）。

---

## 复核结论与处理建议

复核日期 2026-12-03，代码基线 `99478bb3`。逐条读源码确认触发路径；没法在本机复现的（依赖 Mac 自带 rsync、Docker 版本）单独标「存疑」。
定级口径：**High** = 现网按正常操作就能触发，且丢数据、卡死定时任务或白花钱；**Medium** = 确实有问题，但要特定操作时机或只影响验收 / 体验；**Low** = 边界输入、防御性加固或只在开发环境出现。

### 复核后总览

| 原编号 | 问题 | 原级别 | 复核 | 最终 | 处理 |
| --- | --- | --- | --- | --- | --- |
| H2 | 解读写回 `_codes()` 不分片，超 5000 条被码表 422 | High | 成立 | **High** | 第一批修 |
| H4 | 政策类型部分列导入清空序号、定义 | High | 成立 | **High** | 第一批修 |
| H1 | 批量采纳在保存点里 `commit()` | High | 成立，触发条件窄 | Medium | 第一批修 |
| H6 | 「跑全部」与「重跑失败」加锁顺序相反 | High | 成立，要同时点同一任务 | Medium | 第一批修 |
| H7 | 样本试跑写操作末尾 `view()` 再调 `reconcile_stale()` | High | 成立，触发窗口很小 | Medium | 第一批修 |
| H11 | `make p6-restore` 的迁移校验必失败 | High | 成立；恢复本身成功，只是校验步骤失败 | Medium | 第一批修 |
| H13 | P6 里智库→码表密钥对不上，静默用内置字典 | High | 成立，只影响 P6 | Medium | 第一批修 |
| H9 | 导入结果弹窗缓存初始密码文件，退出不清 | High | 成立，增量风险小 | Medium | 第二批 |
| H10 | 未保存守卫挡住 401 跳登录页 | High | 成立，可点导航脱困 | Medium | 第二批 |
| H3 | `IN (...)` 不分片，超 32767 参数 | High | 成立，目前数据量碰不到 | Medium | 第二批 |
| H5 | 幂等 pipeline-runs 并发重试误删目录 | High | 理论竞态，唯一调用方不会并发重发 | Low | 择机加固 |
| H8 | IAM Outbox 非 HTTP 异常不回写、租约偏短 | High | 找不到现有事件能触发；单 worker 不会抢租约 | Low | 择机加固 |
| H12 | macOS openrsync 忽略 `--chmod` | High | **存疑**，本机无法验证 | Low | 先验证，再加同步前检查 |
| M1–M13、M16–M18 | 见下文逐条 | Medium | 成立 | Low | 第二、三批 |
| M14 | 招中标「刷新总量」叠加轮询链 | Medium | **不成立** | — | 不处理 |
| M15 | Docker 26+ 不发布 internal 网络端口 | Medium | **与现网不符** | — | 不处理 |
| L1–L16 | 见下文逐条 | Low | 基本成立（L14、L16 部分不需处理） | Low | 第三批 / 随手 |

### High（2 项）

**H2 解读写回码表查询不分片 —— 成立，保持 High。**
`interpreting._codes()` 把一批所有「非新增」解读行一次 POST 给 `/internal/v1/scenarios/lookup`，码表侧 `items` 上限 5000。每批条数默认 1000、上限 20000，一条政策常解读出好几行，默认配置就可能超过 5000。
码表回 422 后 `internal_clients` 抛 `ApiError`，`_save_interpretations` 还没开始，整批失败。下一批会沿用答好的行（`reuse_run_id`），不再重复花大钱，但待办不变，所以**每批都在同一处失败，解读任务实际上卡死**。
- 建议：`_codes()` 改用已有的 `scenario_rows.lookup()`（去重 + 按 `LOOKUP_CHUNK=5000` 分片），按名称组回填到 `index:position`，不要再另写一份分片。
- 补测：构造 > 5000 行的结果，断言分成多次请求、结果一条不少。

**H4 政策类型部分列导入清空已有字段 —— 成立，保持 High。**
`import_policy_types` 用 `parse_sheet_async`（缺的列给空串），只保护了「优先级」。只带「政策类型 + 优先级」两列的表导入后，已有行的「序号」「定义」会被改成空。政策类型码表的定义会被 AI 类型判断引用，清空后不易察觉。
- 建议：改用 `parse_sheet_with_fields_async`，只更新表头里有的列（智库标签导入已是这个口径）；`keep_priority` 的特例随之删掉。新增行照旧取全部字段。
- 补测：部分列导入后，没出现的列保持原值；列在但单元格为空时按现有规则处理（应与产品确认：空格子是「清空」还是「不改」，建议沿用优先级的「空 = 不改」）。

### Medium（8 项）

**H1 批量采纳在保存点里提交 —— 成立，降为 Medium。**
已核对 SQLAlchemy 2.0.54：保存点上下文里 `session.commit()` 会提交到最外层，紧接着 `_locked()` 查询时 `_trans_ctx_check` 抛 `InvalidRequestError`，不在 `except ApiError` 里，整批 500。
触发前提是该候选之前单个采纳时改过名、码表写入失败（`adopted_name` 非空且 `_written_before` 为假），所以比较少见；但一旦出现，这个候选永远不能批量采纳，而且同批排在它之后的都不会处理。
- 建议：`adopt()` 里需要「先提交名称」的分支，在 `session.in_nested_transaction()` 时直接抛 409（「上次单独采纳用过「X」，请单个采纳」），批量路径把它记进 `skipped`；单个采纳路径不变。
- 补测：`test_scenario_engine.py` 里给一个候选预置 `adopted_name`，批量采纳应跳过它、其余照常完成。

**H6 「跑全部」与「重跑失败」加锁顺序相反 —— 成立，降为 Medium。**
`batch_runs.retry_run` 先锁模板再锁任务（注释写明是为了和删模板同序），`batch_run_all.run_all` 先锁任务（`require_editable(lock=True)`）再锁模板（`_ensure_prompt_idle`）。两人同时对**同一个任务**点「跑全部」和「重跑失败」会死锁，PostgreSQL 杀掉一个，页面 500。
- 建议：`run_all` 先不加锁读任务拿到 `prompt_id`，锁模板，再 `lock=True` 重读任务（照 `retry_run` 的写法）。

**H7 样本试跑写操作末尾再纠正心跳 —— 成立，降为 Medium。**
`start` / `retry` / `stop` 拿着模板或任务行锁、改完数据后调用 `view()`，`view()` 又调 `reconcile_stale()`，有超时任务时会在持锁状态下更新别的任务行并 `commit()`。这正是 `reconcile_stale` 注释里禁止的用法（只能在请求开头、加锁之前调用）。`start`、`retry` 开头已纠正过一次，第二次几乎总是空跑；`stop` 开头没纠正，窗口稍大。
- 建议：`view()` 加参数 `reconcile: bool = True`，三个写入口传 `False`；`stop` 开头补一次 `reconcile_stale`。

**H11 `make p6-restore` 迁移校验必失败 —— 成立，降为 Medium。**
两处都对：服务镜像 `USER appuser`、`/srv` 归 root，`verify_restore_p6.py` 不带 `-u 0` 往 `migrations/versions/` 写探针文件会 `PermissionError`；审计库在 `restore.sh` 末尾已由 `secure-audit-db.sh` 收归超级用户，用 `audit_app` 跑 `alembic upgrade` 改 `alembic_version` 必然没有权限。
数据恢复（`restore.sh`）本身已经完成，失败的是后面的校验，所以不影响真实恢复，但文档里的验收步骤跑不通、会让人误判恢复失败。
- 建议：写、删探针文件用 `exec -T -u 0`；audit-service 那一轮照 `Makefile` 的 `migrate_audit` 传超级用户的 `AUDIT_DATABASE_URL`，跑完再执行一次 `secure-audit-db.sh`。改完在服务器 P6 上实跑一次 `make p6-restore`。

**H13 P6 智库→码表内部密钥不一致 —— 成立，降为 Medium。**
`docker-compose.p6.yml` 把 `THINKTANK_CODEBOOK_SERVICE_SECRET` 改成 `p6-only-change-me-internal`，codebook-service 的 `CODEBOOK_INTERNAL_CALLER_SECRETS` 在 P6 没有覆盖，仍是 `dev-only-…`，智库每次 401 后用内置字典和内置省份列表兜底。P6 因此从没走通真实的「智库→码表」调用。只影响验收环境。
- 建议：在 P6 叠加文件里给 codebook-service 显式写 `CODEBOOK_INTERNAL_CALLER_SECRETS`（ai / policy / thinktank 三个都写成 P6 值），和 IAM、审计的写法一致；再加一条 P6 集成断言：智库取字典不走兜底（日志里没有 `codebook_thinktank_dicts_fallback`）。

**H9 导入结果弹窗缓存初始密码文件 —— 成立，降为 Medium。**
`importResultUi` 是 App 级单例，`report_blob` 在退出登录、令牌清空时都不清。弹窗是模态的，主动退出点不到；但会话过期跳登录页时弹窗还挂在页面上，下一个人登录后能点「下载校验报告」。
实际增量风险有限：同一个文件导入当时已经被 `downloadBlob` 自动存到这台电脑的下载目录里。
- 建议：`onAccessTokenChange` 收到空令牌时清空 `importResultUi`（`visible=false`、`result=null`）；弹窗关闭后也清掉 `result`。

**H10 未保存守卫挡住 401 跳登录 —— 成立，降为 Medium。**
保存请求遇到 401 时 `saving` 仍为 `true`，`canLeave()` 直接返回 `false`，`router.replace('login')` 被取消；`signingOut` 已置 `true`，后续 401 不再触发跳转。用户停在已清空身份的页面上，每个请求都报「登录已失效」，要自己点导航（再确认放弃修改）或刷新才回到登录页。主动退出时抽屉是模态的，点不到账号菜单，这一半不成立。
- 建议：`onBeforeRouteLeave` 改成 `(to) => to.name === 'login' || canLeave()`；会话失效时不再问「放弃修改」。

**H3 `IN (...)` 不分片 —— 成立，降为 Medium（容量隐患）。**
asyncpg 单条语句最多 32767 个绑定参数。`taken_relation_keys` 的键数约等于一批解读行数（每批条数上限 20000 时可能超）；`crawlconfig` 的几处按网站编码 / 规则 ID 查，现在信源约 2 万行，还碰不到。
- 建议：在 `platform_common` 加一个按 5000 分片执行 `IN` 查询的小工具，替换报告列出的这几处，以及 Low 9 的 `thinktank_dicts.existing_names`；带 `FOR UPDATE` 的 `site_rows`、`apply_rule_dates` 分片后仍按主键顺序加锁。可与 H2 一起改。

### Low（35 项）

原 High 降级的三项：
- **H5**（pipeline-runs 幂等重试竞态）：唯一调用方政策服务每批生成新的 `client_run_id`，没有自动重发；超时走 `/stop` 插已取消占位，`create()` 撞主键后会正确清理，这条路径已处理。只有将来出现并发重发同一 ID 的调用方才会触发。择机加固：快照先写临时目录，插库成功后再 `rename` 到正式目录。
- **H8**（IAM Outbox）：`map_outbox_to_ingest` 只做字典映射，事件 payload 来自 JSONB，找不到能抛异常的输入；worker 外层 `except Exception` 会记日志后继续。`iam-worker` 只有一个，批次串行，租约过期不会被别人抢走。择机加固：映射放进 `try`，异常时按永久拒收停放；租约设成不少于「批量 × 单次超时」（≥ 100 秒）。
- **H12**（rsync `--chmod`）：**存疑**。不确定 macOS 自带 `/usr/bin/rsync` 是否会静默忽略 `--chmod`：不支持时也可能直接报错退出。建议先在 Mac 上跑 `rsync --version` 并用一个 0600 文件实测。无论结论如何，都在 `sync-to-server.sh` 同步前加一道检查：`git ls-files -z | xargs -0 find … -prune ! -perm -004 -print` 发现不可读文件就中止并给出 `chmod a+r` 提示。这样不依赖 rsync 的实现。

原 Medium 降级的 16 项（均成立，影响小）：
| 编号 | 复核说明 | 建议 |
| --- | --- | --- |
| M1 | 外部有 Traefik 20MB 上限，内部调用方都是自家服务 | 补挂 `RequestBodyLimitMiddleware`，和其他服务一致 |
| M2 | 只有有权限的人自己看到错的环比 | `module_key` 按已知模块根白名单校验，不在名单回 422 |
| M3 | 只有手填极端日期才 500 | `date_from` / `date_to` 限定在 2000–2100 年 |
| M4 | 唯一调用方是页面访问上报，强制改密的会话记一条访问无害 | 和 authorize 口径对齐，补上 `must_change_password` 校验 |
| M5 | 事件照常入库，只是归在 `iam` 模块，按「角色」筛不到 | `event_map` 补 `iam.role.protect_denied → system.roles / protect` |
| M6 | 未保存的新模板没有测试样本，带变量试发会把占位符原样发给模型 | 未保存且含 `@【…】` 时回 422「先保存并上传测试样本」；只引用系统码表时照常填充 |
| M7 | 持锁等外部 HTTP 只挡同一行的并发编辑；「耗尽连接池」说法夸大（不持锁也占着这条连接） | 场景审核是有意在锁内写码表，保持现状；`sample_runs.start`、`releases` 能在加锁前取码表的挪到锁前 |
| M8 | 只在任务收尾写 `failed.csv` 的那一刻同时下载才会截断 | `write_failed` 改用 `storage.write_atomic` 的「写临时文件再替换」 |
| M9 | 只有 worker 被停（发版重启）时少记在途那几行 | 取消时若请求已被接收（`accepted`），按字数估算记一笔，和现有「拿不到用量按字数估」同一口径 |
| M10 | 标题只填「.」「..」或控制字符才会存成空 | `title = sanitize_title(raw_title) or clean_name`，编辑接口同样处理 |
| M11 | 临时目录、写源文件、拉起 soffice 遇到磁盘满等 `OSError` 时回 500 而不是摘要 | `_convert_once` 整体包一层 `OSError` → 记失败标记、返回 `None` |
| M12 | 首次导航进行中再触发一次导航才会误跳登录页，实际很少 | `bootstrap()` 保存在途 Promise，并发调用时 `await` 它 |
| M13 | Element Plus 远程搜索自带 300ms 防抖，乱序仍可能 | 加请求序号，只认最后一次 |
| M16 | 新克隆 `make dev-up` 后招中标鉴权失败；本机不跑 dev-up，现网 `.env` 已配置 | `.env.example` 与 compose 默认值改成 `dev-only-change-me-internal` |
| M17 | 空卷第一次初始化时可能提前报健康，下游会自动重启恢复 | `pg_isready -h 127.0.0.1 -U …` |
| M18 | 现网 8443 用的 `dynamic.https.yml` 所有路由**已经**挂了 `secure-headers`，只有 HTTP 的 `dynamic.yml`（P6 / 开发）缺 | `dynamic.yml` 的 API 路由补上，与 https 版保持一致 |

原 Low 16 项：
| 编号 | 复核 | 建议 |
| --- | --- | --- |
| L1 | 成立 | 格式重问前检查 `stop` |
| L2 | 成立但只是假设：方舟、千帆返回的都是整数 | `int()` 包 `try`，解析不了当 0 并记日志 |
| L3 | 成立 | 同 M3，限定日期范围 |
| L4 | 成立：`logout_all`、`password_change` 被算进「业务操作次数」 | 加进 `NON_BUSINESS_ACTIONS`（一行改动） |
| L5 | `side_engine` 没 dispose 成立（影响仅限进程退出）；IPv4-mapped 只在把公司出口配成 `::ffff:` 写法时才会出现 | `lifespan` 里一并 dispose；`_office_networks` 套 `_unmapped` |
| L6 | 成立，只在未配置爬虫库时出现 | 抛 `DependencyUnavailableError`（503） |
| L7 | 成立：解读行有源政策 ID 但基础标签已删的，既不计入跳过也不计入缺失 | 计入 `skipped`，说明「基础标签已删除」 |
| L8 | 成立，需同网站两条规则栏目同名这类极端数据 | 冲突判断前先算出升级后的 `CONVERT` 再查 |
| L9 | `existing_names` 同 H3（码表量级远小于上限）；`scenario_sync` 长度校验成立 | 并入 H3 的分片工具；同步前按模型列宽校验 |
| L10 | `authz_scopes` 非 dict 是鉴权依赖异常时的兜底，正常路径不会走到；导出文件名不含自定义日期成立 | 文件名在 `custom` 时带上起止日期 |
| L11 | 成立 | `except (pymysql.MySQLError, OSError)` 一并转 503 |
| L12 | 潜在风险，现有调用方不会原地修改数组 | `restore()` 对数组默认值做拷贝 |
| L13 | 成立；前端路由已有 CSP（`script-src 'self'`，不含 `unsafe-inline`），`javascript:` 链接点了也不会执行 | 仍加协议白名单（只认 http / https） |
| L14 | `v-perm` 目前没有模板在用 | **不处理**；真要用时再改成响应式 |
| L15 | 成立 | 先 `umask 077` 再生成；非 root 时提示属主 |
| L16 | `smoke` 回退不可达成立（管道退出码取 `cut`）；`restore.sh` 的 GRANT 建议加 `-v ON_ERROR_STOP=1`；`lib_guard.sh` 漏写 `thinktank_db` **不成立**，它落到 `*)` 分支同样被拒，只是提示语不同 | 改 smoke 端口取值写法；GRANT 加 `ON_ERROR_STOP`；`lib_guard` 可顺手把 `thinktank_db` 加进开发库分支，让提示更准 |

### 不成立（2 项）

- **M14 招中标轮询链叠加**：`loadTotals()` 只在 `onMounted` 和「刷新总量」按钮里调用，按钮绑了 `:loading="totalsLoading"`，轮询期间 `totalsLoading` 一直为 `true`，按钮是禁用的，点不出第二条链；函数开头也会 `clearTimeout`。不处理。
- **M15 Docker 26+ 不发布 internal 网络端口**：现网 `36.134.128.137:5433` 从外网实测能连（见 `docs/guides/部署与维护.md`），说明当前环境端口发布正常；本机按约定不跑 `make dev-up`。不处理；以后升级服务器 Docker 时留意 Navicat 是否还能连上。

### 修复批次

1. **第一批（真实可触发，影响数据、费用或卡死任务）**：H2、H4、H1、H6、H7、H13、H11。H2 与 H3 可一起改（共用分片工具）。每项都补上述单测；H11、H13 改完在服务器跑一次 `bash scripts/p6-on-server.sh` 和 `make p6-restore`。
2. **第二批（安全与体验，改动都很小）**：H9、H10、H3、M18、M5、L4、M10、M11、M16、M17、H12 的同步前检查。
3. **第三批 / 顺手改**：其余 Low。
4. **不处理**：M14、M15、L14；H5、H8 只在相关代码改动时顺带加固。

每一批照常过 `make check` 与 `make test-unit`；前端改动按 `docs/guides/部署与维护.md` 同步并重建 `frontend` 后再验证。

---

## 落实状态与验收记录

实施日期：2026-12-04（基于基线 `99478bb3`）。

### 修复完成清单（共 42 项）

- **第一批（7 项）**：H1、H2、H4、H6、H7、H11、H13 — 全部完成并补齐单测/集成断言。
- **第二批（11 项）**：H3（与 L9 共用 `packages/platform-common/platform_common/queries.py` 5000 分片工具）、H9、H10、H12、M5、M10、M11、M16、M17、M18、L4 — 全部完成。
- **第三批（24 项）**：M1、M2、M3、M4、M6、M7（`ai-service` 锁前预取系统码表）、M8、M9、M12、M13、L1、L2、L3、L5、L6、L7、L8、L9、L10、L11、L12、L13、L15、L16 — 全部完成。
- **按复核结论跳过（5 项）**：H5、H8、M14、M15、L14（2026-12-06 补做，见下方「跳过项补做」）。
- **评审复核补强与同步修正**：
  - `scripts/sync-to-server.sh`：将同步前权限检查与 `rsync` 统一为同一份 `EXCLUDES` 清单，覆盖 `git ls-files -z --cached --others --exclude-standard` 中的常规文件（`004`）及父目录（`005`），自动跳过排除项并输出精确 `chmod` 命令。
  - `scripts/verify_restore_p6.py`：`AUDIT_DATABASE_URL` 凭据段经 `urllib.parse.quote(..., safe="")` 编码。
  - `tests/p6/accept.py`：A17 补充 `thinktank-service` 日志不含 `codebook_thinktank_dicts_fallback` 断言。
  - `services/audit-service/app/core/iam_directory.py`：IAM `/internal/v1/authenticate` 返回 403 时映射为 `PermissionDeniedError`（不记 `iam_authenticate_failed`）；去重 `validate_overview_dates()`。
  - `services/policy-service`：`mysql_source.py` 直接抛出 `DependencyUnavailableError`；`scenario_decisions.py` 将 `session.in_nested_transaction()` 校验前移至 `_written_before()` 之前；分片查询测试改用显式 `chunk_size` 参数；同步修正 `tests/test_aitag_integration.py::test_rows_not_run_before_the_cost_limit_are_read_again_next_time` 以对齐 `99478bb3` 已提交的断点写入语义。
  - `services/ai-service`：精简 `row_asking.py` `on_cancel` 透传与 `releases.py` 锁前 `code_table` 预取判断。
  - `CLAUDE.md`：在「公共能力一律放 platform-common」表格补充 `queries.py`。

### 验收结果

- **`make check`**：PASS（全部 8 个 Python 包 `ruff` / `mypy` / `lint-imports`、前端 `type-check` / `build` / `eslint --max-warnings=0`、`scan_scope.py`、`check_code_rules.py`、`check_contracts.py`、`test_migrate_check.sh`、`check_openapi.sh` 均零错误）。
- **`make test-unit`**：PASS（`platform-common` 259、`iam-service` 354/2 skipped、`audit-service` 67、`codebook-service` 129/1 skipped、`policy-service` 446/31 skipped、`ai-service` 283/11 skipped、`tender-service` 76、`thinktank-service` 176、`frontend` 157 文件 1103 用例，全部 0 失败）。
- **服务器隔离 P6 集成验收（`bash scripts/p6-on-server.sh` → `make P6_SERVER=1 test-integration`）**：100% PASS
  - `tests/p6/accept.py`：`p6_accept_ok`（含 A17 `codebook_thinktank_dicts_fallback` 日志断言，H13 验证通过）
  - `tests/p6/upload_limits.py`：`upload_gateway_auth_and_limits_ok`
  - `tests/p6/business_patch.py`：`business_patch_ok`
  - `scripts/scheduler-integration.sh`：`31 passed in 4.57s`
  - `scripts/ai-integration.sh`：`11 passed in 2.37s`
  - `scripts/iam-integration.sh`：`2 passed in 1.00s`
  - `scripts/test_restore_owner.sh`：`restore_owner_ok`
- **服务器隔离 P6 恢复校验（`make P6_SERVER=1 p6-up` → `p6-backup` → `p6-restore` → `p6-down`）**：100% PASS（H11 验证通过；全部 6 个服务均输出 `restore_next_migration_ok`、`audit_db_secured db=audit_p6_db owner=postgres`、`RESTORE_MIGRATIONS_OK`，验证后已 `p6-down` 清理）。
- **服务器隔离 P6 Playwright E2E（`make P6_SERVER=1 test-e2e`）**：`49 passed, 22 failed`；22 项失败均已核对为基线既有 UI/文案漂移（如 `admin-ux.spec.ts` 列数 `34/34` vs `38/38`、已移除的手工「新增」按钮、`navigation.spec.ts` 侧栏宽度、`module-regressions.spec.ts:383` 折叠筛选栏等；H9 导入弹窗断言 `L375-381` 已通过），非本次修复引入回归。

### 跳过项补做（2026-12-06）

- **H5**（`ai-service` 流水线任务快照）：快照和沿用的答案先写进本请求自己的临时目录 `<data_dir>/staging/<任务ID>.<随机串>/`（`storage.staging_dir`），
  任务行插入、占住这个 ID 之后才整体改名成 `runs/<任务ID>`（`storage.publish_dir`）；撞主键输了的请求只删自己的临时目录，不再碰赢家的任务目录。
  建任务途中进程被杀留下的临时目录，由 worker 的留存清理（`retention._sweep_staging`）一天后删掉。单测：同 ID 并发重试不删、不改赢家目录；插库前任务目录不存在；留存清理只删超过一天的临时目录。
- **H8**（`iam-service` Outbox）：事件转不成审计请求（映射抛错、不是合法 JSON）直接停放为 dead；发送时意外的非 HTTP 错误照常回写、计次重试，不再停在 delivering。
  默认租约 30 → 120 秒（`IAM_WORKER_LEASE_SECONDS`，compose 和 `.env.example` 同步），单次请求超时从 worker 里的写死值提成配置项 `worker_request_timeout_seconds`（默认 5 秒，compose 不传）；
  一批串行投递时，轮到某条时租约已不够一次超时的，本批剩下的不再发、留给下一轮重新认领（服务器 `.env` 若显式写了 30 也不会拿着过期租约投递）。5 条新单测撤回修复后均失败。
- **M14**（招中标总量轮询）：原判断不变（按钮在轮询期间处于加载禁用，触发不了）。仍加了轮询序号：重新开始轮询时旧链路的在途请求作废，正确性不再依赖按钮状态。
- **M15**（Docker 新版不发布 internal 网络端口）：不改 compose（把 postgres 加进 `gateway` 网络会让数据库能出网）；`docs/guides/部署与维护.md`「连数据库」补了升级 Docker 后的检查步骤和 SSH 隧道替代办法。
- **L14**（`v-perm`）：没有任何模板在用，删除指令、注册和它的单测，按钮权限统一用 auth store 的 `canExport` / `canFull`（响应式）；设计文档里「`v-permission` 指令」一句同步改掉。
