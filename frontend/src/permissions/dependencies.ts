import type { EffectivePermission } from '@/api/types'
import { effectiveModuleLevel, type ModuleEntry } from './catalog'
import { canRead, canWrite, mergeLevels, type GrantLevel } from './levels'
import type { Grants } from './matrix'

/** 跨模块强依赖提示：引导管理员一并补齐关联权限，避免用户进去后看不到数据或按钮全灰。 */
export interface PermissionDependencyHint {
  sourceCode: string
  targetCode: string
  targetGroupCode: string
  /** warning：保存前弹窗提醒（如未选任何 AI 模板类型，进入后完全看不到模板）；info：行内温和提示。 */
  severity: 'warning' | 'info'
  badge: string
  message: string
}

const AI_CATEGORY_CODES = ['ai.category.policy', 'ai.category.customer', 'ai.category.tender'] as const
const AI_ENTRY_CODES = ['ai.prompts', 'ai.batch_runs'] as const
const POLICY_RETAG_CODES = ['policy.base_tags', 'policy.interpretations'] as const

const SHORT_INHERITED_TEXT: Record<GrantLevel, string> = {
  NONE: '',
  READ: '仅查看',
  EXPORT: '可导出',
  MANAGE: '可管理',
  FULL: '导出+管理',
}

/** 从用户最终生效权限里提取「仅来自启用角色」的继承档位（排除单独授权与停用角色）。 */
export function buildInheritedGrants(items: EffectivePermission[]): Grants {
  const out: Grants = {}
  for (const item of items) {
    const roleLevels = item.sources.filter(src => src.role_id !== null && src.active).map(src => src.level)
    const merged = mergeLevels(...roleLevels)
    if (merged !== 'NONE') out[item.resource_code] = merged
  }
  return out
}

/** 生成行旁「角色已有：…」提示文案；无角色继承时返回空串。 */
export function formatInheritedSummary(module: ModuleEntry, inherited?: Grants): string {
  if (!inherited) return ''
  const raw = inherited[module.code] ?? 'NONE'
  const effective = effectiveModuleLevel(module, raw)
  const dl = Boolean(module.downloadCode && raw !== 'NONE' && (inherited[module.downloadCode] ?? 'NONE') !== 'NONE')
  const base = SHORT_INHERITED_TEXT[effective]
  if (!base) return ''
  return dl ? `角色已有：${base} · 可下载` : `角色已有：${base}`
}

function effectiveOf(code: string, grants: Grants, inherited?: Grants): GrantLevel {
  return mergeLevels(grants[code], inherited?.[code])
}

/** 计算当前勾选状态下存在的跨模块关联权限提示（按源模块编码索引）。 */
export function collectDependencyHints(grants: Grants, inherited?: Grants): Record<string, PermissionDependencyHint> {
  const out: Record<string, PermissionDependencyHint> = {}
  const hasAnyAiCategory = AI_CATEGORY_CODES.some(code => canRead(effectiveOf(code, grants, inherited)))
  if (!hasAnyAiCategory) {
    for (const code of AI_ENTRY_CODES) {
      if (!canRead(effectiveOf(code, grants, inherited))) continue
      out[code] = {
        sourceCode: code,
        targetCode: 'ai.category.policy',
        targetGroupCode: 'ai',
        severity: 'warning',
        badge: '需选模板类型',
        message: '尚未勾选任何模板类型（政策 / 客户 / 招投标），进入后将看不到任何模板与任务，点击前往勾选',
      }
    }
  }

  if (canWrite(effectiveOf('policy.scenario_candidates', grants, inherited))
    && !canWrite(effectiveOf('codebook.scenarios', grants, inherited))) {
    out['policy.scenario_candidates'] = {
      sourceCode: 'policy.scenario_candidates',
      targetCode: 'codebook.scenarios',
      targetGroupCode: 'codebook.dictionary',
      severity: 'info',
      badge: '采纳需场景码表管理',
      message: '「采纳」和「合并」需要同时具备「行业场景码表」的管理权限，点击快速定位补勾',
    }
  }

  if (!canWrite(effectiveOf('policy.ai_tagging', grants, inherited))) {
    for (const code of POLICY_RETAG_CODES) {
      if (!canWrite(effectiveOf(code, grants, inherited))) continue
      out[code] = {
        sourceCode: code,
        targetCode: 'policy.ai_tagging',
        targetGroupCode: 'policy',
        severity: 'info',
        badge: '重打标需政策AI打标',
        message: '如需使用「重新打标」功能，请一并勾选「政策AI打标」管理权限，点击快速定位',
      }
    }
  }

  return out
}

/** 找出保存前值得拦截确认的强依赖缺口（目前为已开通 AI 提示词/批量任务但未选任何模板类型）。 */
export function findBlockingDependencyHints(grants: Grants, inherited?: Grants): PermissionDependencyHint[] {
  const hints = Object.values(collectDependencyHints(grants, inherited)).filter(h => h.severity === 'warning')
  const seen = new Set<string>()
  return hints.filter(hint => {
    const key = `${hint.targetGroupCode}:${hint.targetCode}`
    if (seen.has(key)) return false
    seen.add(key)
    return true
  })
}
