import { describe, expect, it } from 'vitest'

import type { EffectivePermission } from '@/api/types'
import type { ModuleEntry } from './catalog'
import {
  buildInheritedGrants,
  collectDependencyHints,
  findBlockingDependencyHints,
  formatInheritedSummary,
} from './dependencies'

const knowledge: ModuleEntry = {
  code: 'thinktank.knowledge',
  name: '资料库',
  levels: ['NONE', 'READ', 'EXPORT', 'MANAGE', 'FULL'],
  writes: ['上传文件'],
  downloadCode: 'thinktank.knowledge.download',
}
const rolesMod: ModuleEntry = {
  code: 'system.roles',
  name: '角色与权限',
  levels: ['NONE', 'READ', 'MANAGE'],
  writes: ['新增'],
}

describe('buildInheritedGrants & formatInheritedSummary', () => {
  it('只合并启用角色带来的权限，忽略单独授权和停用角色', () => {
    const items: EffectivePermission[] = [
      {
        resource_code: 'thinktank.knowledge',
        resource_name: '资料库',
        group_name: '智库',
        level: 'FULL',
        sources: [
          { role_id: 'r1', role_name: '导出角色', level: 'EXPORT', active: true },
          { role_id: 'r2', role_name: '停用角色', level: 'MANAGE', active: false },
          { role_id: null, role_name: '单独授权', level: 'MANAGE', active: true },
        ],
      },
      {
        resource_code: 'thinktank.knowledge.download',
        resource_name: '资料库下载',
        group_name: '智库',
        level: 'READ',
        sources: [{ role_id: 'r1', role_name: '导出角色', level: 'READ', active: true }],
      },
      {
        resource_code: 'system.roles',
        resource_name: '角色与权限',
        group_name: '系统管理',
        level: 'FULL',
        sources: [{ role_id: 'r3', role_name: '角色管', level: 'FULL', active: true }],
      },
    ]
    const inherited = buildInheritedGrants(items)
    expect(inherited).toEqual({
      'thinktank.knowledge': 'EXPORT',
      'thinktank.knowledge.download': 'READ',
      'system.roles': 'FULL',
    })
    expect(formatInheritedSummary(knowledge, inherited)).toBe('角色已有：可导出 · 可下载')
    // 没有导出动作的模块存 FULL 也只展示「可管理」
    expect(formatInheritedSummary(rolesMod, inherited)).toBe('角色已有：可管理')
    expect(formatInheritedSummary(knowledge, {})).toBe('')
  })
})

describe('collectDependencyHints & findBlockingDependencyHints', () => {
  it('开通提示词模板或批量任务但未选任何模板类型时给出 warning 提醒', () => {
    const hints = collectDependencyHints({ 'ai.prompts': 'READ', 'ai.batch_runs': 'EXPORT' })
    expect(hints['ai.prompts']?.severity).toBe('warning')
    expect(hints['ai.prompts']?.targetCode).toBe('ai.category.policy')
    expect(hints['ai.batch_runs']?.severity).toBe('warning')
    // 合并去重后只需弹出一条阻断提醒
    expect(findBlockingDependencyHints({ 'ai.prompts': 'READ', 'ai.batch_runs': 'EXPORT' })).toHaveLength(1)

    // 勾选任一模板类型或角色已继承模板类型后提醒消失
    expect(collectDependencyHints({ 'ai.prompts': 'READ', 'ai.category.policy': 'READ' })['ai.prompts']).toBeUndefined()
    expect(collectDependencyHints({ 'ai.prompts': 'READ' }, { 'ai.category.tender': 'READ' })['ai.prompts']).toBeUndefined()
  })

  it('新增场景审核与政策标签管理缺少关联权限时给出 info 提示', () => {
    const hints = collectDependencyHints({
      'policy.scenario_candidates': 'MANAGE',
      'policy.base_tags': 'FULL',
    })
    expect(hints['policy.scenario_candidates']?.targetCode).toBe('codebook.scenarios')
    expect(hints['policy.scenario_candidates']?.severity).toBe('info')
    expect(hints['policy.base_tags']?.targetCode).toBe('policy.ai_tagging')
    expect(hints['policy.base_tags']?.severity).toBe('info')
    // 补齐关联权限后提示消失
    const resolved = collectDependencyHints({
      'policy.scenario_candidates': 'MANAGE',
      'codebook.scenarios': 'MANAGE',
      'policy.base_tags': 'FULL',
      'policy.ai_tagging': 'FULL',
    })
    expect(resolved).toEqual({})
  })
})
