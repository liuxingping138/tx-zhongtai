// @vitest-environment happy-dom
import { defineComponent, reactive } from 'vue'
import { mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

const reportMock = vi.hoisted(() => vi.fn<(payload: unknown) => Promise<{ recorded: boolean }>>(() => Promise.resolve({ recorded: true })))
const tokenMock = vi.hoisted(() => vi.fn(() => 'test-jwt'))
const csrfMock = vi.hoisted(() => vi.fn(() => 'test-csrf'))

vi.mock('@/api/overview', () => ({ reportPageVisit: reportMock }))
vi.mock('@/api/session', () => ({ getAccessToken: tokenMock, getCsrfToken: csrfMock }))
vi.mock('vue-router', () => ({ useRoute: () => routeState }))

import { resolveTrackedPage, useActivityTracker } from './useActivityTracker'

const routeState = reactive<{ path: string; fullPath: string; meta: Record<string, unknown> }>({
  path: '/thinktank/knowledge',
  fullPath: '/thinktank/knowledge',
  meta: { title: '资料库' },
})

const Harness = defineComponent({
  setup() {
    useActivityTracker()
    return () => null
  },
})

describe('useActivityTracker 前台有效时长采集', () => {
  const fetchSpy = vi.fn(() => Promise.resolve(new Response()))

  beforeEach(() => {
    vi.useFakeTimers()
    reportMock.mockClear()
    fetchSpy.mockClear()
    tokenMock.mockReturnValue('test-jwt')
    routeState.path = '/thinktank/knowledge'
    routeState.fullPath = '/thinktank/knowledge'
    routeState.meta = { title: '资料库' }
    vi.stubGlobal('fetch', fetchSpy)
    Object.defineProperty(document, 'visibilityState', { value: 'visible', configurable: true })
  })

  afterEach(() => {
    vi.useRealTimers()
    vi.unstubAllGlobals()
  })

  it('挂载立即上报进入事件、活跃计时并周期心跳、切页与隐藏时刷新', async () => {
    const wrapper = mount(Harness)
    expect(reportMock).toHaveBeenCalledTimes(1)
    expect(reportMock).toHaveBeenLastCalledWith(
      expect.objectContaining({
        page_path: '/thinktank/knowledge',
        page_title: '资料库',
        module_key: 'thinktank',
        duration_seconds: 0,
      }),
    )

    // 前台交互并走过 60 秒触发心跳
    vi.advanceTimersByTime(30_000)
    window.dispatchEvent(new Event('keydown'))
    vi.advanceTimersByTime(30_000)
    expect(reportMock).toHaveBeenCalledTimes(2)
    expect((reportMock.mock.calls[1]?.[0] as { duration_seconds: number }).duration_seconds).toBeGreaterThanOrEqual(59)

    // 切换路由：先上报旧页累计时长，再开启新页访次
    vi.advanceTimersByTime(5_000)
    routeState.path = '/policy/interpretations'
    routeState.fullPath = '/policy/interpretations'
    routeState.meta = { title: '政策解读列表' }
    await wrapper.vm.$nextTick()
    expect(reportMock).toHaveBeenCalledTimes(4)
    expect(reportMock.mock.calls[2]?.[0]).toMatchObject({ page_path: '/thinktank/knowledge', duration_seconds: 65 })
    expect(reportMock.mock.calls[3]?.[0]).toMatchObject({ page_path: '/policy/interpretations', duration_seconds: 0 })

    // 隐藏标签页触发 keepalive fetch
    vi.advanceTimersByTime(10_000)
    Object.defineProperty(document, 'visibilityState', { value: 'hidden', configurable: true })
    document.dispatchEvent(new Event('visibilitychange'))
    expect(fetchSpy).toHaveBeenCalledWith(
      '/api/v1/audit/visits',
      expect.objectContaining({ method: 'POST', keepalive: true }),
    )

    // 切回前台恢复计时，卸载时再刷一次
    Object.defineProperty(document, 'visibilityState', { value: 'visible', configurable: true })
    document.dispatchEvent(new Event('visibilitychange'))
    vi.advanceTimersByTime(3_000)
    window.dispatchEvent(new Event('pagehide'))
    wrapper.unmount()
    expect(fetchSpy).toHaveBeenCalledTimes(2)
  })

  it('只在内层容器里滚动阅读也算在场，不会 5 分钟后停表', () => {
    const wrapper = mount(Harness)
    const pane = document.createElement('div')
    document.body.appendChild(pane)
    // 4 分钟时在内层列表里滚了一下（scroll 不冒泡），之后又用滚轮翻了一下
    vi.advanceTimersByTime(240_000)
    pane.dispatchEvent(new Event('scroll'))
    vi.advanceTimersByTime(60_000)
    pane.dispatchEvent(new Event('wheel', { bubbles: true }))
    vi.advanceTimersByTime(120_000)
    const last = reportMock.mock.calls.at(-1)?.[0] as { duration_seconds: number }
    // 没收到内层滚动的话，从进页面起 5 分钟就停表，最后一次只能报到 300 秒左右
    expect(last.duration_seconds).toBeGreaterThanOrEqual(419)
    wrapper.unmount()
    pane.remove()
  })

  it('心跳失败后下一次补报，即使之后没有新增停留秒数', async () => {
    const wrapper = mount(Harness)
    await Promise.resolve()
    // 5 分钟没操作就不再计时（停在 300 秒）。第 6 次心跳（360 秒）报的是最后那 1 秒，让它失败：
    // 之后秒数不再增长，旧写法发送前就记成「已报」，这 1 秒永远补不回来
    let calls = 1
    reportMock.mockImplementation(() => {
      calls += 1
      return calls === 7 ? Promise.reject(new Error('network')) : Promise.resolve({ recorded: true })
    })
    for (let i = 0; i < 6; i += 1) {
      vi.advanceTimersByTime(60_000)
      await Promise.resolve()
      await Promise.resolve()
    }
    const failed = reportMock.mock.calls.at(-1)?.[0] as { duration_seconds: number }
    expect(failed.duration_seconds).toBe(300)

    // 已空闲，秒数不再增长；失败的那次没被记成「已报」，下一次心跳照样补发
    reportMock.mockImplementation(() => Promise.resolve({ recorded: true }))
    const before = reportMock.mock.calls.length
    vi.advanceTimersByTime(60_000)
    expect(reportMock.mock.calls.length).toBe(before + 1)
    expect(reportMock.mock.calls.at(-1)?.[0]).toMatchObject({ duration_seconds: failed.duration_seconds })
    wrapper.unmount()
  })

  it('无登录令牌时不发送请求，未知路由也能回退解析', () => {
    tokenMock.mockReturnValue('')
    const wrapper = mount(Harness)
    expect(reportMock).not.toHaveBeenCalled()
    wrapper.unmount()
    expect(resolveTrackedPage({ path: '/custom/page', meta: { title: '自定义' } })).toEqual({
      pagePath: '/custom/page',
      pageTitle: '自定义',
      moduleKey: 'custom',
    })
    expect(resolveTrackedPage({ path: '/', meta: {} })).toBeNull()
  })
})
