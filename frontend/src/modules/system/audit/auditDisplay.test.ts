import { describe, expect, it } from 'vitest'

import { changeView, errorText, sourceLabel, summaryText, targetText, valueText } from './auditDisplay'

describe('summaryText', () => {
  it('去掉和人员列重复的操作人、标准 UUID 与 32 位十六进制 ID', () => {
    const row = { summary: '修改用户 / 张三 / 3f2a1b4c-1111-2222-3333-444455556666', actor_name_snapshot: '张三' }
    expect(summaryText(row)).toBe('修改用户')
    expect(summaryText({ summary: '发起批量任务 / 系统管理员 / 2685c6e77c72442fb12aa7ada011cf66', actor_name_snapshot: '系统管理员' })).toBe('发起批量任务')
    expect(summaryText({ summary: '编辑提示词模板 / 244f52bee7bc4a01aef1ffca4e77debe', actor_name_snapshot: '系统管理员' })).toBe('编辑提示词模板')
  })

  it('将定时任务英文编码与老日志英文事件码转为中文', () => {
    expect(summaryText({ summary: '手动执行定时任务 / 系统管理员 / tender_stats', actor_name_snapshot: '系统管理员' })).toBe('手动执行定时任务 / 招中标统计同步')
    expect(summaryText({ summary: '修改政策 AI 打标设置 / 系统管理员 / policy_ai_interpret', actor_name_snapshot: '系统管理员' })).toBe('修改政策 AI 打标设置 / 政策解读')
    expect(summaryText({ summary: '手动执行增量同步 / 系统管理员 / crawler-v1', actor_name_snapshot: '系统管理员' })).toBe('手动执行增量同步 / 爬虫监测增量同步')
    expect(summaryText({ summary: 'thinktank.statistics.exported / 系统管理员', actor_name_snapshot: '系统管理员' })).toBe('导出统计汇报')
  })

  it('其余有意义的部分保留；动作名本身不去掉', () => {
    expect(summaryText({ summary: '导出信源 / 张三 / 新增3条', actor_name_snapshot: '张三' })).toBe('导出信源 / 新增3条')
    expect(summaryText({ summary: '编辑模型配置 / 系统管理员 / deepseek-v4-flash', actor_name_snapshot: '系统管理员' })).toBe('编辑模型配置 / deepseek-v4-flash')
    expect(summaryText({ summary: '登录失败 / zhangsan', actor_name_snapshot: null })).toBe('登录失败 / zhangsan')
    expect(summaryText({ summary: null, actor_name_snapshot: null })).toBe('-')
  })
})

describe('valueText', () => {
  it('空、是否、状态、清单都换成页面说法', () => {
    expect(valueText(null)).toBe('-')
    expect(valueText('')).toBe('-')
    expect(valueText(true)).toBe('是')
    expect(valueText('disabled')).toBe('停用')
    expect(valueText(['编辑', '查看'])).toBe('编辑、查看')
    expect(valueText([])).toBe('-')
    expect(valueText({ a: 1 })).toBe('{"a":1}')
  })
})

describe('targetText / sourceLabel', () => {
  it('对象类型、来源服务写中文，认不出的原样', () => {
    expect(targetText('user', 'u1')).toBe('用户 · u1')
    expect(targetText(null, null)).toBe('-')
    expect(targetText('mystery', null)).toBe('mystery')
    expect(sourceLabel('policy-service')).toBe('政策服务')
    expect(sourceLabel('x-service')).toBe('x-service')
  })

  it('失败原因写中文', () => {
    expect(errorText('locked_account')).toBe('这个账号输错次数过多，已锁定')
    expect(errorText(null)).toBe('-')
    expect(errorText('new_code')).toBe('new_code')
  })
})

describe('changeView', () => {
  it('身份服务的写法：前后对比在内层 changes，事件本身的字段不重复列', () => {
    const view = changeView({
      actor_id: 'a1',
      target_id: 't1',
      outcome: 'success',
      status: 'active',
      changes: { department: { before: '未分配', after: '研究部' }, status: { before: 'active', after: 'disabled' } },
    })
    expect(view.diffs).toEqual([
      { key: 'department', label: '部门', before: '未分配', after: '研究部' },
      { key: 'status', label: '状态', before: '启用', after: '停用' },
    ])
    expect(view.facts).toEqual([{ key: 'status', label: '状态', value: '启用' }])
  })

  it('其他服务的写法：顶层就是变更，说明类字段列成键值', () => {
    const view = changeView({ name: { before: '甲', after: '乙' }, exported_rows: 12, filters: { q: '水' } })
    expect(view.diffs).toEqual([{ key: 'name', label: '名称', before: '甲', after: '乙' }])
    expect(view.facts).toEqual([
      { key: 'exported_rows', label: '导出行数', value: '12' },
      { key: 'filters', label: '筛选条件', value: '{"q":"水"}' },
    ])
  })

  it('没有变更时两块都空', () => {
    expect(changeView(null)).toEqual({ diffs: [], facts: [] })
  })
})
