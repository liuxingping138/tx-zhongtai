/** 全局页面访问与前台有效停留时长采集器：仅在前台可见且 5 分钟内有交互时计时。 */
import { onBeforeUnmount, onMounted, watch } from 'vue'
import { useRoute, type RouteLocationNormalizedLoaded } from 'vue-router'

import { reportPageVisit, type PageVisitPayload } from '@/api/overview'
import { getAccessToken, getCsrfToken } from '@/api/session'

const IDLE_THRESHOLD_MS = 5 * 60 * 1000
const HEARTBEAT_INTERVAL_MS = 60 * 1000
const INTERACTION_THROTTLE_MS = 2000
// 算「有交互」的事件。scroll 不冒泡，页面又多在内层容器里滚（布局、表格、PDF 阅读器），只挂在 window 冒泡阶段
// 收不到；滚轮、触控板滚动也不产生 pointerdown / mousemove。都挂在捕获阶段，只滚动阅读的人才不会 5 分钟后被当成离开。
const INTERACTION_EVENTS = ['pointerdown', 'keydown', 'scroll', 'wheel', 'mousemove'] as const
const INTERACTION_LISTEN: AddEventListenerOptions = { passive: true, capture: true }

const CANONICAL_TITLES: Record<string, string> = {
  '/overview': '平台概览',
  '/policy/sources': '信源管理',
  '/policy/crawler-monitoring': '爬虫监测',
  '/policy/crawler-config': '爬虫配置统计',
  '/policy/base-tags': '政策基础标签表',
  '/policy/interpretations': '政策解读列表',
  '/policy/scenario-candidates': '新增场景审核',
  '/tender/statistics': '招标统计分析',
  '/tender/purchaser': '招标基础数据',
  '/tender/winbid': '中标基础数据',
  '/thinktank/statistics': '智库统计',
  '/thinktank/knowledge': '资料库',
  '/thinktank/reports': '报告库',
  '/thinktank/proposals': '方案库',
  '/thinktank/favorites': '我的收藏',
  '/codebook/policy-types': '政策类型码表',
  '/codebook/scenarios': '行业场景码表',
  '/codebook/area-codes': '省市区编码表',
  '/codebook/thinktank/file-types': '文件类别码表',
  '/codebook/thinktank/departments': '客户部门归属码表',
  '/codebook/thinktank/industries': '行业类别码表',
  '/codebook/thinktank/product-types': '产品类别码表',
  '/codebook/thinktank/provinces': '省份码表',
  '/codebook/thinktank/market-categories': '市场类别码表',
  '/ai/prompts': '提示词模板',
  '/ai/batch-runs': '批量任务',
  '/ai/models': '模型配置',
  '/ai/billing': '费用账单',
  '/system/users': '用户管理',
  '/system/departments': '部门管理',
  '/system/roles': '角色与权限',
  '/system/sessions': '在线用户',
  '/system/login-logs': '登录日志',
  '/system/audit': '操作日志',
  '/system/scheduler': '任务调度',
  '/system/ip-whitelist': '访问白名单',
  '/profile': '个人设置',
}

const SKIP_PATHS = new Set(['/', '/login', '/forbidden', '/no-modules', '/unavailable', '/network-denied', '/service-unavailable'])

function newVisitKey(): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID()
  }
  return `v-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`
}

function metaText(value: unknown): string {
  return typeof value === 'string' ? value : ''
}

export function resolveTrackedPage(route: Pick<RouteLocationNormalizedLoaded, 'path' | 'meta'>): {
  pagePath: string
  pageTitle: string
  moduleKey: string
} | null {
  const canonical = metaText(route.meta?.menuPath) || route.path
  if (!canonical || SKIP_PATHS.has(canonical)) return null
  const moduleKey = canonical.split('/')[1] || 'other'
  const pageTitle = CANONICAL_TITLES[canonical] || metaText(route.meta?.title) || canonical
  return { pagePath: canonical, pageTitle, moduleKey }
}

function sendKeepalive(payload: PageVisitPayload): void {
  const token = getAccessToken()
  if (!token || typeof fetch !== 'function') return
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    Authorization: `Bearer ${token}`,
  }
  const csrf = getCsrfToken()
  if (csrf) headers['X-CSRF-Token'] = csrf
  void fetch('/api/v1/audit/visits', {
    method: 'POST',
    headers,
    body: JSON.stringify(payload),
    credentials: 'include',
    keepalive: true,
  }).catch(() => undefined)
}

export function useActivityTracker(): void {
  const route = useRoute()
  let visitKey = ''
  let current: { pagePath: string; pageTitle: string; moduleKey: string } | null = null
  let activeSeconds = 0
  let lastSentSeconds = -1
  let lastInteractionAt = Date.now()
  let tickTimer: ReturnType<typeof setInterval> | null = null
  let flushTimer: ReturnType<typeof setInterval> | null = null

  function buildPayload(): PageVisitPayload | null {
    if (!current || !visitKey) return null
    return {
      visit_key: visitKey,
      page_path: current.pagePath,
      page_title: current.pageTitle,
      module_key: current.moduleKey,
      duration_seconds: activeSeconds,
    }
  }

  function flush(useKeepalive = false): void {
    const payload = buildPayload()
    if (!payload || !getAccessToken()) return
    if (payload.duration_seconds === lastSentSeconds) return
    if (useKeepalive) {
      // 页面隐藏、关闭时只能用 keepalive 发出去，拿不到结果，发了就算
      lastSentSeconds = payload.duration_seconds
      sendKeepalive(payload)
      return
    }
    // 成功后才记「已报到第几秒」：失败了下一次心跳照样补报（服务端按 visit_key 取最大值，重复报不会多算）
    const key = payload.visit_key
    void reportPageVisit(payload)
      .then(() => {
        if (key === visitKey) lastSentSeconds = Math.max(lastSentSeconds, payload.duration_seconds)
      })
      .catch(() => undefined)
  }

  function startPage(): void {
    const next = resolveTrackedPage(route)
    if (current && next && current.pagePath === next.pagePath) return
    flush(false)
    current = next
    visitKey = next ? newVisitKey() : ''
    activeSeconds = 0
    lastSentSeconds = -1
    lastInteractionAt = Date.now()
    if (current) flush(false)
  }

  function markInteraction(): void {
    const now = Date.now()
    if (now - lastInteractionAt >= INTERACTION_THROTTLE_MS) {
      lastInteractionAt = now
    }
  }

  function onVisibilityChange(): void {
    if (document.visibilityState === 'hidden') {
      flush(true)
    } else {
      lastInteractionAt = Date.now()
    }
  }

  function onPageHide(): void {
    flush(true)
  }

  onMounted(() => {
    startPage()
    tickTimer = setInterval(() => {
      if (document.visibilityState === 'visible' && Date.now() - lastInteractionAt <= IDLE_THRESHOLD_MS) {
        activeSeconds += 1
      }
    }, 1000)
    flushTimer = setInterval(() => {
      if (document.visibilityState === 'visible' && activeSeconds > lastSentSeconds) {
        flush(false)
      }
    }, HEARTBEAT_INTERVAL_MS)

    for (const name of INTERACTION_EVENTS) window.addEventListener(name, markInteraction, INTERACTION_LISTEN)
    window.addEventListener('pagehide', onPageHide)
    document.addEventListener('visibilitychange', onVisibilityChange)
  })

  watch(() => route.fullPath, () => {
    startPage()
  })

  onBeforeUnmount(() => {
    flush(true)
    if (tickTimer) clearInterval(tickTimer)
    if (flushTimer) clearInterval(flushTimer)
    for (const name of INTERACTION_EVENTS) window.removeEventListener(name, markInteraction, { capture: true })
    window.removeEventListener('pagehide', onPageHide)
    document.removeEventListener('visibilitychange', onVisibilityChange)
  })
}
