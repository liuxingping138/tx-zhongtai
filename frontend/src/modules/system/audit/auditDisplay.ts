/** 操作日志里各字段怎么给人看：对象类型、来源服务、摘要、变更内容都换成中文，空值一律写「-」。 */

import type { AuditEventItem } from '@/api/types'
import { ACTION_LABELS } from '@/utils/auditLabels'

export const EMPTY = '-'

/** 对象类型（target_type）→ 中文。没登记的原样显示。 */
export const TARGET_LABELS: Record<string, string> = {
  user: '用户',
  role: '角色',
  department: '部门',
  resource: '模块',
  catalog: '权限目录',
  session: '登录会话',
  session_id: '登录会话',
  ip: 'IP',
  ip_whitelist: '访问白名单',
  scheduled_job: '定时任务',
  source: '信源',
  base_tag: '政策基础标签',
  interpretation: '政策解读',
  scenario: '行业场景',
  scenario_candidate: '新增场景',
  crawler_site: '爬虫网站',
  crawler_config_report: '爬虫配置报告',
  policy_type: '政策类型',
  area_code: '省市区编码',
  prompt_template: '提示词模板',
  batch_run: '批量任务',
  ai_model: '模型',
  knowledge_file: '资料库文件',
  report_file: '报告库文件',
  proposal_file: '方案库文件',
  record: '记录',
  event: '事件',
}

/** 上报的服务（source_service）→ 中文。 */
export const SOURCE_LABELS: Record<string, string> = {
  'iam-service': '系统管理（身份服务）',
  'audit-service': '操作日志服务',
  'policy-service': '政策服务',
  'codebook-service': '码表服务',
  'ai-service': 'AI提问服务',
  'tender-service': '招投标服务',
  'thinktank-service': '智库服务',
}

/** 变更里的字段名 → 中文。没登记的原样显示（新字段不至于看不到）。 */
export const FIELD_LABELS: Record<string, string> = {
  username: '用户名',
  display_name: '显示名',
  phone: '电话',
  email: '邮箱',
  status: '状态',
  department: '部门',
  name: '名称',
  parent: '上级部门',
  leader: '负责人',
  sort_order: '排序',
  code: '编码',
  description: '说明',
  reason: '原因',
  note: '备注',
  roles: '角色',
  role: '角色',
  role_name: '角色名称',
  role_ids: '角色ID',
  roles_added: '新增角色',
  roles_removed: '移除角色',
  resource: '模块',
  resource_code: '模块编码',
  level: '档位',
  grants: '授权',
  grant_changes: '授权变更',
  ip_range: 'IP',
  expires_at: '到期时间',
  must_change_password: '首次登录须改密',
  session_id: '登录会话',
  revoked_count: '下线设备数',
  sessions_deleted: '清理会话数',
  tokens_deleted: '清理令牌数',
  exported_rows: '导出行数',
  filters: '筛选条件',
  rows: '条数',
  row_count: '条数',
  count: '数量',
  total: '总数',
  inserted: '新增条数',
  deleted: '删除条数',
  deleted_visits: '删除访问记录数',
  retention_days: '保留天数',
  file: '文件',
  file_name: '文件名',
  file_ids: '文件',
  title: '标题',
  category: '类型',
  version: '版本号',
  site_code: '网站编码',
  site_name: '网站名称',
  type_name: '类型名称',
  county_id: '区县编码',
  county_name: '区县名称',
  industry_scenario_code: '行业场景编码',
  scenario_tag: '场景标签',
  crawler_status: '爬虫状态',
  data_status: '数据状态',
  from: '原来',
  into: '合并到',
  step: '步骤',
  model_id: '模型',
  prompt_id: '模板',
  run_id: '任务',
  from_run: '来源任务',
  release_no: '上线版本',
  project_status: '项目状态',
  record_id: '记录ID',
  view: '查看内容',
}

/** 结果（outcome）→ 中文。 */
export const OUTCOME_LABELS: Record<string, string> = { success: '成功', failure: '失败', denied: '拒绝' }

/** 失败、拒绝的原因（error_code）→ 中文。没登记的原样显示。 */
export const ERROR_LABELS: Record<string, string> = {
  unauthenticated: '密码错误或账号不存在',
  disabled: '账号已停用',
  locked: '输错次数过多，已锁定',
  locked_account: '这个账号输错次数过多，已锁定',
  locked_ip: '这个网络出口输错次数过多，已暂时限制',
  wrong_old_password: '原密码输错',
  password_changed: '改了密码，其他设备下线',
  last_superadmin: '不能停用或删除最后一个超级管理员',
  protected_superadmin: '不能操作超级管理员',
  privilege_exceeds_actor: '对方权限比自己大',
  unpublished_or_directory: '模块未发布或是目录',
}

export function errorText(code: string | null | undefined): string {
  return code ? (ERROR_LABELS[code] ?? code) : EMPTY
}

/** 状态类的值换成页面上的说法。 */
const VALUE_LABELS: Record<string, string> = {
  active: '启用',
  disabled: '停用',
  deleted: '已删除',
}

/** 这些是事件本身的信息（谁、对谁、结果、请求号、IP、设备），详情上面已经单独列了，不在「变更」里重复。 */
const META_KEYS = new Set([
  'actor_id', 'actor_name', 'actor_name_snapshot', 'target_id', 'outcome', 'request_id',
  'client_ip', 'user_agent', 'changes',
])

/** 定时任务编码（target_id）→ 中文任务名，供摘要列把英文任务编码换成可读名称。 */
export const SCHEDULED_JOB_LABELS: Record<string, string> = {
  crawler: '爬虫监测增量同步',
  'crawler-v1': '爬虫监测增量同步',
  'crawler-v2': '爬虫监测增量同步',
  crawler_config: '爬虫配置同步',
  tender_stats: '招中标统计同步',
  audit_cleanup: '清理到期操作日志',
  iam_session_cleanup: '清理失效会话',
  policy_ai: '政策 AI 打标',
  policy_ai_type: '政策类型判断',
  policy_ai_interpret: '政策解读',
  policy_ai_opportunity: '政策市场机会',
  policy_ai_scenario: '新增场景找相似',
  policy_ai_enrich: '新增场景补描述',
}

/** 既匹配带横杠的 36 位标准 UUID，也匹配无横杠的 32 位十六进制 ID（如 AI 模板 / 批量任务主键）。 */
const OPAQUE_ID = /^(?:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}|[0-9a-f]{32})$/i

export function fieldLabel(key: string): string {
  return FIELD_LABELS[key] ?? key
}

export function targetLabel(type: string | null | undefined): string {
  return type ? (TARGET_LABELS[type] ?? type) : EMPTY
}

export function sourceLabel(service: string | null | undefined): string {
  return service ? (SOURCE_LABELS[service] ?? service) : EMPTY
}

/** 一个值给人看：空写「-」，是否写是 / 否，状态换中文，清单用顿号连，其余对象压成一行 JSON。 */
export function valueText(value: unknown): string {
  if (value === null || value === undefined || value === '') return EMPTY
  if (Array.isArray(value)) return value.length ? value.map(valueText).join('、') : EMPTY
  return scalarText(value)
}

function scalarText(value: unknown): string {
  switch (typeof value) {
    case 'boolean': return value ? '是' : '否'
    case 'string': return VALUE_LABELS[value] ?? value
    case 'number': return String(value)
    default: return JSON.stringify(value)
  }
}

/** 对象：「用户 · 3f2a…」；没有对象写「-」。 */
export function targetText(type: string | null | undefined, id: string | null | undefined): string {
  if (!type && !id) return EMPTY
  return [type ? targetLabel(type) : '', id ?? ''].filter(Boolean).join(' · ')
}

/**
 * 摘要列：上报时拼的是「动作 / 操作人 / 对象 ID」，操作人已经在「人员」列，UUID/32位ID 是一串看不懂的编号，
 * 显示时去掉这两段，并把定时任务英文编码、老日志英文动作码换成中文（老日志不用重写）。
 */
export function summaryText(row: Pick<AuditEventItem, 'summary' | 'actor_name_snapshot'>): string {
  if (!row.summary) return EMPTY
  const parts = row.summary.split(' / ').map(part => part.trim()).filter(Boolean)
  const kept = parts
    .filter((part, index) => index === 0 || (part !== row.actor_name_snapshot && !OPAQUE_ID.test(part)))
    .map((part, index) => (index === 0 ? (ACTION_LABELS[part] ?? part) : (SCHEDULED_JOB_LABELS[part] ?? part)))
  return kept.join(' / ') || EMPTY
}

export interface ChangeDiff { key: string; label: string; before: string; after: string }
export interface ChangeFact { key: string; label: string; value: string }

function isDiff(value: unknown): value is { before: unknown; after: unknown } {
  return typeof value === 'object' && value !== null && !Array.isArray(value) && 'before' in value && 'after' in value
}

/**
 * 「变更」拆成两块：改了什么（修改前 → 修改后）和其他说明（导出几行、按什么筛的…）。
 * 身份服务把整个事件内容放在 changes 里、真正的前后对比在其中的 changes 字段，两种写法都认。
 */
export function changeView(changes: Record<string, unknown> | null | undefined): { diffs: ChangeDiff[]; facts: ChangeFact[] } {
  const diffs: ChangeDiff[] = []
  const facts: ChangeFact[] = []
  if (!changes || typeof changes !== 'object') return { diffs, facts }
  const nested = changes.changes
  const sources: [string, unknown][] = [
    ...(nested && typeof nested === 'object' && !Array.isArray(nested) ? Object.entries(nested) : []),
    ...Object.entries(changes).filter(([key]) => !META_KEYS.has(key)),
  ]
  for (const [key, value] of sources) {
    if (isDiff(value)) diffs.push({ key, label: fieldLabel(key), before: valueText(value.before), after: valueText(value.after) })
    else facts.push({ key, label: fieldLabel(key), value: valueText(value) })
  }
  return { diffs, facts }
}
