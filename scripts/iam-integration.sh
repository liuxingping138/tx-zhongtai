#!/usr/bin/env bash
# 在 P6 的 Postgres 里建专用临时库 iam_test，跑 IAM 有效权限查询的真实库测试
# （services/iam-service/tests/test_effective_levels_integration.py：启用角色 + 单独授权取最高档，停用角色、未发布模块不算）。
# 由 make test-integration 调用，需要 P6 已经起来。测试自己会拒绝 iam_test 以外的库名。
#
# 写法同 scripts/scheduler-integration.sh：服务器上（P6_SERVER=1）借 P6 的 IAM 镜像跑 pytest，本机直接 uv run。
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
compose="${P6_COMPOSE:?需要 P6_COMPOSE}"
docker_cmd="${DOCKER:-docker}"
# shellcheck disable=SC1091
set -a && . "$root/deploy/compose/.p6.env" && set +a

db=iam_test
# shellcheck disable=SC2086
$compose exec -T postgres sh -c "psql -v ON_ERROR_STOP=1 -U \"\$POSTGRES_USER\" -d postgres \
  -c 'DROP DATABASE IF EXISTS $db' -c 'CREATE DATABASE $db OWNER \"$IAM_DB_USER\"'" >/dev/null

# shellcheck disable=SC2086
$compose exec -T \
  -e IAM_DATABASE_URL="postgresql+asyncpg://$IAM_DB_USER:$IAM_DB_PASSWORD@postgres:5432/$db" \
  iam-service .venv/bin/alembic upgrade head

url="postgresql+asyncpg://$IAM_DB_USER:$IAM_DB_PASSWORD@127.0.0.1:$POSTGRES_HOST_PORT/$db"
tests="tests/test_effective_levels_integration.py"
if [ "${P6_SERVER:-}" = "1" ]; then
  install_dev='uv venv --quiet /tmp/venv && uv export --quiet --frozen --extra dev --no-emit-project --no-emit-package platform-common -o /tmp/req.txt \
    && uv pip install --quiet --python /tmp/venv/bin/python --require-hashes -r /tmp/req.txt \
    && uv pip install --quiet --python /tmp/venv/bin/python --no-deps -e ../../packages/platform-common -e .'
  # shellcheck disable=SC2086
  $docker_cmd run --rm --network host --user 0 \
    -e PYTHONDONTWRITEBYTECODE=1 -e UV_CACHE_DIR=/uv-cache -e UV_PROJECT_ENVIRONMENT=/tmp/venv \
    -e UV_PYTHON_DOWNLOADS=never \
    -e IAM_INTEGRATION=1 -e IAM_DATABASE_URL="$url" \
    -v tx-zhongtai-p6-uv-cache:/uv-cache \
    -v "$root/packages:/work/packages:ro" -v "$root/services/iam-service:/work/services/iam-service:ro" \
    -w /work/services/iam-service \
    tx-zhongtai-p6-iam-service:latest \
    sh -c "$install_dev && uv run --no-sync pytest -q -p no:cacheprovider $tests"
else
  (cd "$root/services/iam-service" && IAM_INTEGRATION=1 IAM_DATABASE_URL="$url" \
    uv run pytest -q -p no:cacheprovider $tests)
fi
