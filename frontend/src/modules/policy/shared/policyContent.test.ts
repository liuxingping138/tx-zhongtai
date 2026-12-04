// @vitest-environment happy-dom
import { flushPromises, mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'

import type { PolicyContent as PolicyContentData } from '@/api/policy'
import PolicyContent from './PolicyContent.vue'
import { PREVIEW_PARAGRAPHS, paragraphs, safeSourceUrl, shownParagraphs } from './policyContent'

describe('政策正文的段落', () => {
  it('按换行分段，空行和首尾空白去掉', () => {
    expect(paragraphs(' 第一段 \n\n第二段\n  \n')).toEqual(['第一段', '第二段'])
  })

  it('长正文先给前几段，展开后全给；短正文不折叠', () => {
    const long = Array.from({ length: PREVIEW_PARAGRAPHS + 3 }, (_, index) => `第 ${index + 1} 段`)
    expect(shownParagraphs(long, false)).toHaveLength(PREVIEW_PARAGRAPHS)
    expect(shownParagraphs(long, true)).toHaveLength(PREVIEW_PARAGRAPHS + 3)
    expect(shownParagraphs(['仅一段'], false)).toEqual(['仅一段'])
  })
})

describe('safeSourceUrl 与 PolicyContent 原网页链接协议校验', () => {
  it('仅放行 http 与 https 协议', () => {
    expect(safeSourceUrl('https://gov.cn/doc?id=1')).toBe('https://gov.cn/doc?id=1')
    expect(safeSourceUrl('  http://gov.cn/doc  ')).toBe('http://gov.cn/doc')
    expect(safeSourceUrl('HTTPS://gov.cn/doc')).toBe('HTTPS://gov.cn/doc')
  })

  it('拦截 javascript / data / 相对路径及空值', () => {
    expect(safeSourceUrl('javascript:alert(1)')).toBe('')
    expect(safeSourceUrl('JAVASCRIPT:alert(1)')).toBe('')
    expect(safeSourceUrl('data:text/html,<script>alert(1)</script>')).toBe('')
    expect(safeSourceUrl('vbscript:msgbox(1)')).toBe('')
    expect(safeSourceUrl('/relative/path')).toBe('')
    expect(safeSourceUrl('')).toBe('')
    expect(safeSourceUrl(null)).toBe('')
    expect(safeSourceUrl(undefined)).toBe('')
  })

  function mountContent(sourceUrl: string) {
    const data: PolicyContentData = {
      title: '测试政策',
      text: '正文内容',
      chars: 4,
      issued_at: '2026-01-01',
      source_url: sourceUrl,
    }
    return mount(PolicyContent, {
      props: { load: () => Promise.resolve(data) },
      global: {
        stubs: {
          ParagraphSkeleton: true,
          'el-button': true,
        },
      },
    })
  }

  it('组件允许 http / https 渲染原文链接，拦截 javascript:', async () => {
    const allowed = mountContent('https://www.gov.cn/policy/123')
    await flushPromises()
    const link = allowed.find('a.policy-content__link')
    expect(link.exists()).toBe(true)
    expect(link.attributes('href')).toBe('https://www.gov.cn/policy/123')

    const blocked = mountContent('javascript:alert(1)')
    await flushPromises()
    expect(blocked.find('a.policy-content__link').exists()).toBe(false)
  })
})
