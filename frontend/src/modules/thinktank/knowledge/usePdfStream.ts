import type { PDFDocumentLoadingTask, PDFDocumentProxy, PDFPageProxy } from 'pdfjs-dist'
import { ref, shallowRef } from 'vue'

import { DEFAULT_PAGE_SIZE, type PageSize } from './pdfLayout'
import { textSource, type PageTextSource } from './pdfSearch'
import { documentOptions, isCancelled, isInvalidPdf, responseStatus, type PdfJsLib } from './pdfjs'

/** idle 没有文档；invalid 拿到的不是 PDF（服务端回了摘要文本），由上层改用文本显示。 */
export type PdfStatus = 'idle' | 'loading' | 'ready' | 'error' | 'invalid'

export interface PdfStreamDeps {
  load: () => Promise<Pick<PdfJsLib, 'getDocument'>>
  getToken: () => string
  /** 续期访问令牌；被拒或连不上时抛错。 */
  refresh: () => Promise<unknown>
  /**
   * 打开前取这份文件现在的 ETag（HEAD，空串表示没有）。之后每段 Range 带 If-Match：
   * 服务端预览缓存在看的途中被淘汰重做、字节变了，回 412 而不是把新文件的字节当旧文件的段给 PDF.js。
   */
  probe?: (url: string) => Promise<string>
}

const HTTP_UNAUTHORIZED = 401
const HTTP_PRECONDITION_FAILED = 412

/** 重开就能好的取数失败：令牌过期（先续期）、文件在看的途中换了一份（直接重开）。 */
function needsReopen(err: unknown): boolean {
  const status = responseStatus(err)
  return status === HTTP_UNAUTHORIZED || status === HTTP_PRECONDITION_FAILED
}

/** 被后一次打开取代：按 PDF.js 的取消处理，不显示成错误。 */
function superseded(): Error {
  const err = new Error('superseded')
  err.name = 'AbortException'
  return err
}

function failureText(err: unknown): string {
  const status = responseStatus(err)
  if (status === 403) return '没有权限查看这份原文'
  if (status === HTTP_UNAUTHORIZED) return '登录已失效，请重新登录后再看'
  if (status === HTTP_PRECONDITION_FAILED) return '原文刚刚更新过，请重试'
  if (status === 404) return '原文不存在或已被删除'
  if (status !== null && status >= 500) return '文件服务暂时不可用，请稍后重试'
  return '原文加载失败，请重试'
}

/**
 * 按 Range 分段读一份 PDF：PDF.js 只取当前要画的页用到的那几段。
 *
 * - 打开时用当前令牌；PDF.js 打开后请求头就定了，所以收到 401 时续期一次、用新令牌重新打开（只重试一次）。
 *   之后某页取数 401（令牌在看的过程中过期）同样续期后重开，页码由调用方保留。
 * - 打开前 HEAD 取 ETag，之后每段 Range 带 If-Match；看的途中服务端换了一份（412）就重开，页码由调用方保留。
 * - 换文档、离开页面立即 destroy：中止还在路上的 Range 请求，释放 worker 里的文档。
 */
export function usePdfStream(deps: PdfStreamDeps) {
  const status = ref<PdfStatus>('idle')
  const errorText = ref('')
  const numPages = ref(0)
  const baseSize = ref<PageSize>({ ...DEFAULT_PAGE_SIZE })
  const doc = shallowRef<PDFDocumentProxy | null>(null)
  /** 每打开一次加一：页面组件据此丢掉上一份文档的渲染结果。 */
  const generation = ref(0)
  let task: PDFDocumentLoadingTask | null = null
  let seq = 0
  let url = ''
  let reloading: Promise<void> | null = null

  async function release() {
    const oldTask = task
    task = null
    doc.value = null
    numPages.value = 0
    // loadingTask.destroy 中止在途的 Range 请求，连带销毁已打开的文档和 worker 里的数据；失败也不影响换下一份。
    await oldTask?.destroy().catch(() => undefined)
  }

  async function attempt(target: string, mine: number): Promise<PDFDocumentProxy> {
    const lib = await deps.load()
    // 加载 PDF.js 的这段时间里又换了记录：不再建文档，否则没人销毁它
    if (mine !== seq) throw superseded()
    const etag = deps.probe ? await deps.probe(target) : ''
    if (mine !== seq) throw superseded()
    task = lib.getDocument(documentOptions(target, deps.getToken(), undefined, etag))
    return task.promise
  }

  async function openWithRefresh(target: string, mine: number): Promise<PDFDocumentProxy> {
    try {
      return await attempt(target, mine)
    } catch (err) {
      if (mine !== seq || !needsReopen(err)) throw err
      // 失败的那次也要 destroy：每次 getDocument 都单独起一个 worker 线程，不 destroy 就一直留着
      const failed = task
      task = null
      await failed?.destroy().catch(() => undefined)
      // 412：取 ETag 和 PDF.js 第一段之间文件刚好换了一份，重取一次 ETag 再开
      if (responseStatus(err) === HTTP_UNAUTHORIZED) await deps.refresh()
      return attempt(target, mine)
    }
  }

  function fail(err: unknown) {
    if (isCancelled(err)) return
    status.value = isInvalidPdf(err) ? 'invalid' : 'error'
    errorText.value = failureText(err)
  }

  async function settle(pdf: PDFDocumentProxy, mine: number) {
    doc.value = pdf
    const first = await pdf.getPage(1)
    if (mine !== seq) return
    const viewport = first.getViewport({ scale: 1 })
    baseSize.value = { width: viewport.width, height: viewport.height }
    numPages.value = pdf.numPages
    generation.value += 1
    status.value = 'ready'
  }

  /** 打开一份文档（空串表示关掉）。同一时刻只认最后一次调用。 */
  async function open(target: string): Promise<void> {
    const mine = ++seq
    url = target
    errorText.value = ''
    status.value = target ? 'loading' : 'idle'
    await release()
    if (mine !== seq || !target) return
    try {
      const pdf = await openWithRefresh(target, mine)
      if (mine !== seq) return
      await settle(pdf, mine)
    } catch (err) {
      if (mine === seq) fail(err)
    }
  }

  function getPage(pageNumber: number): Promise<PDFPageProxy> | null {
    return doc.value ? doc.value.getPage(pageNumber) : null
  }

  /** 某页的文字块和每块后面是否换行（和文字层同一份 getTextContent，下标一一对应）：只在查找时才调，按需取那一页的数据。非渲染页读完即 cleanup 释放内存。 */
  async function getPageText(pageNumber: number, keep = false): Promise<PageTextSource | null> {
    const pdf = doc.value
    if (!pdf) return null
    const page = await pdf.getPage(pageNumber)
    try {
      const content = await page.getTextContent()
      return textSource(content.items)
    } finally {
      if (!keep) page.cleanup()
    }
  }

  /**
   * 某页取数或渲染失败：401 说明令牌在看的过程中过期了，续期后重开；412 说明服务端换了一份（预览缓存重做），直接重开。
   * 其他错误留给那一页自己显示。
   */
  async function onPageError(err: unknown): Promise<boolean> {
    if (!needsReopen(err) || !url) return false
    // 几页同时失败只续期、重开一次（??= 右侧只在没有进行中的重开时才求值）
    reloading ??= (responseStatus(err) === HTTP_UNAUTHORIZED ? deps.refresh() : Promise.resolve())
      .then(() => open(url))
      .catch((refreshErr: unknown) => fail(refreshErr))
      .finally(() => { reloading = null })
    await reloading
    return true
  }

  function retry(): Promise<void> {
    return open(url)
  }

  /** 离开页面：中止在途请求、释放文档。 */
  async function close(): Promise<void> {
    seq += 1
    url = ''
    status.value = 'idle'
    await release()
  }

  return { status, errorText, numPages, baseSize, doc, generation, open, retry, getPage, getPageText, onPageError, close }
}
