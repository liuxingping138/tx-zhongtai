#!/bin/sh
# 一次性：给 2026-12-02 修复前的 IAM 审计事件回填/更正「人员」快照（actor_name_snapshot）。
# 在 postgres 容器内用超级用户执行：
#   $DC exec -T postgres sh < deploy/compose/scripts/backfill-audit-actor-name.sh
#
# 修复（49bd55a）前，IAM 管理类事件入队时未带 actor_name，投递映射又误把被操作人的 username 当成操作人，
# 导致建人/删人/分配角色/白名单记成对方，角色/授权/改人/退出/刷新等记为空；但 actor_id 一直是正确的。
# 这里用超级用户从 iam 库导出「用户ID -> 显示名」，只更正 IAM 事件里为空或非 auth 模块与操作人显示名不一致的
# actor_name_snapshot，不动事件内容。账号已物理清除查不到的保持原样。可重复执行。
set -eu

# 用 CSV 导出、导入：显示名里带「|」「\」时，原来的竖线分隔文本格式会错列或把反斜杠当转义吃掉。
MAP=$(psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$IAM_DB_NAME" -c "COPY (
SELECT id::text, display_name FROM iam_users WHERE display_name IS NOT NULL AND display_name <> ''
) TO STDOUT WITH (FORMAT csv)")
[ -n "$MAP" ] || { echo "iam 库里没有用户，不用补"; exit 0; }

printf '%s\n' "$MAP" | psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$AUDIT_DB_NAME" \
  -c "CREATE TEMP TABLE iam_actors (id text, display_name text)" \
  -c "COPY iam_actors FROM STDIN WITH (FORMAT csv)" -c "
UPDATE audit_events AS e SET actor_name_snapshot = u.display_name
FROM iam_actors AS u
WHERE e.source_service = 'iam-service'
  AND e.actor_id = u.id
  AND (
    e.actor_name_snapshot IS NULL
    OR (e.module_code <> 'auth' AND e.actor_name_snapshot <> u.display_name)
  );
" -c "
SELECT coalesce(actor_name_snapshot, '(空)') AS actor_name_snapshot, count(*)
FROM audit_events
WHERE source_service = 'iam-service'
GROUP BY 1 ORDER BY 2 DESC, 1;
"
