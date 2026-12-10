#!/usr/bin/env bash
# 把 Mac 上的源码同步到开发部署机。部署和服务器上跑 P6 共用这一份排除列表。
# 带 --delete：本地删掉的文件在服务器上也删掉，否则会残留并被打进镜像、让 e2e 找到已删除的用例。
# 被 --exclude 的路径在服务器上不会被删除，服务器独有的 .env、密钥目录、P6 运行时文件都靠这份清单保护；
# 往服务器上新增本地没有的文件或目录时，必须先加进下面的排除列表。
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
# .env 里没有这一项时 grep 返回 1，在 pipefail 下会让整个脚本悄悄以 1 退出：没配的项按空值，后面走默认值
env_value() { { grep -E "^$1=" "$root/.env" || true; } | cut -d= -f2- | tr -d "\"'"; }
host="${DEPLOY_HOST:-$(env_value DEPLOY_HOST)}"
user="${DEPLOY_USER:-$(env_value DEPLOY_USER)}"
dest="${DEPLOY_DIR:-$(env_value DEPLOY_DIR)}"
dest="${dest:-/data/tx-zhongtai}"

# 同步到生产目录的必须是提交过的代码：带着没提交、没测过的改动推过去，下一次 up --build 就进了生产，
# 网关的动态配置（watch: true）更是立刻生效。P6 走 scripts/p6-on-server.sh，同步到单独的目录，允许没提交。
if [ -z "${ALLOW_DIRTY:-}" ] && [ -n "$(git -C "$root" status --porcelain)" ]; then
  echo "工作区有没提交的改动，不同步到 ${dest}。先提交；只想跑 P6 用 scripts/p6-on-server.sh。" >&2
  exit 1
fi

# 依赖与缓存在服务器上各自生成；后半段是服务器独有或含密码的文件。
# 同步前权限检查与 rsync 共用这一份排除清单。
EXCLUDES=(
  '.git/'
  'node_modules/'
  '.pnpm-store/'
  '.venv/'
  '__pycache__/'
  '.mypy_cache/'
  '.pytest_cache/'
  '.ruff_cache/'
  '.import_linter_cache/'
  '.coverage'
  'htmlcov/'
  'frontend/dist/'
  'frontend/coverage/'
  'frontend/.vite/'
  '.DS_Store'
  '.claude/'
  '.cursor/'
  '.idea/'
  '.env'
  '/.env.*'
  '*.bak'
  'deploy/secrets/'
  'deploy/backups/'
  'deploy/compose/.p6.*'
  'frontend/e2e/.admin-password'
  'frontend/test-results/'
  'frontend/playwright-report/'
  '.playwright-mcp/'
  '内部平台角色权限表.xlsx'
)

# 同步前检查实际会被同步的跟踪及未忽略文件/目录是否具备全局可读（文件 004 / 目录 005）权限：
# macOS 自带 openrsync 可能忽略 --chmod，0600 文件或 0700 目录原样同步到服务器后会让容器内非 root 的 appuser 报 PermissionError。
unreadable="$(python3 -c '
import os, re, shlex, stat, subprocess, sys

root = sys.argv[1]
patterns = sys.argv[2:]

def glob_to_re(pat: str) -> re.Pattern[str]:
    out = ["^"]
    for ch in pat:
        if ch == "*":
            out.append("[^/]*")
        elif ch == "?":
            out.append("[^/]")
        else:
            out.append(re.escape(ch))
    out.append("$")
    return re.compile("".join(out))

rules = []
for raw in patterns:
    dir_only = raw.endswith("/")
    pat = raw[:-1] if dir_only else raw
    anchored = pat.startswith("/")
    if anchored:
        pat = pat[1:]
    full_path = anchored or ("/" in pat)
    rules.append((dir_only, full_path, glob_to_re(pat)))

def match_one(rel: str, is_dir: bool) -> bool:
    base = os.path.basename(rel)
    for dir_only, full_path, rx in rules:
        if dir_only and not is_dir:
            continue
        if rx.match(rel if full_path else base):
            return True
    return False

def is_excluded(rel: str, is_dir: bool) -> bool:
    parts = rel.split("/")
    for i in range(1, len(parts)):
        if match_one("/".join(parts[:i]), True):
            return True
    return match_one(rel, is_dir)

out = subprocess.check_output(["git", "-C", root, "ls-files", "-z", "--cached", "--others", "--exclude-standard"])
bad_files = []
bad_dirs = []
seen_dirs = set()
for raw in out.split(b"\0"):
    if not raw:
        continue
    rel = raw.decode("utf-8", "surrogateescape")
    if is_excluded(rel, False):
        continue
    path = os.path.join(root, rel)
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        continue
    if stat.S_ISREG(st.st_mode) and not (st.st_mode & stat.S_IROTH):
        bad_files.append(rel)
    cur = os.path.dirname(rel)
    while cur and cur not in seen_dirs:
        seen_dirs.add(cur)
        if not is_excluded(cur, True):
            dpath = os.path.join(root, cur)
            try:
                dst = os.lstat(dpath)
            except FileNotFoundError:
                pass
            else:
                if stat.S_ISDIR(dst.st_mode) and (dst.st_mode & (stat.S_IROTH | stat.S_IXOTH)) != (stat.S_IROTH | stat.S_IXOTH):
                    bad_dirs.append(cur)
        cur = os.path.dirname(cur)

bad_dirs.sort()
bad_files.sort()
bad = [d + "/" for d in bad_dirs] + bad_files
if bad:
    print("\n".join(bad[:10]))
    if len(bad) > 10:
        print(f"... 共 {len(bad)} 项")
    print("修复命令（仅作用于上述待同步路径，不触碰排除列表内的文件或目录）：")
    if bad_files:
        print("  chmod a+r " + " ".join(shlex.quote(f) for f in bad_files))
    if bad_dirs:
        print("  chmod a+rX " + " ".join(shlex.quote(d) for d in bad_dirs))
' "$root" "${EXCLUDES[@]}")"
if [ -n "$unreadable" ]; then
  echo "发现缺少全局可读/可进入权限（文件 004 / 目录 005）的文件或目录，同步后容器内 appuser 将无法访问：" >&2
  printf '%s\n' "$unreadable" >&2
  exit 1
fi

rsync_excludes=()
for pat in "${EXCLUDES[@]}"; do
  rsync_excludes+=(--exclude "$pat")
done

# --chmod=u+rwX,go+rX：Linux 沙盒（umask 077）新建的源码文件本机权限可能是 600，原样同步过去会让容器内非 root 的 appuser 报 PermissionError。
rsync -az --chmod=u+rwX,go+rX --delete -e "ssh -i $HOME/.ssh/tx-zhongtai-deploy -o IdentitiesOnly=yes" \
  "${rsync_excludes[@]}" \
  "$@" "$root/" "$user@$host:$dest/"
