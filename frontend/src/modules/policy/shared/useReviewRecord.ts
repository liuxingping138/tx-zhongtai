import { computed, reactive, ref, shallowRef, watch, type ShallowRef } from 'vue'
import { onBeforeRouteUpdate, useRoute, useRouter, type LocationQuery } from 'vue-router'
import { ElMessage } from 'element-plus'

import { errorMessage, isApiError, isStaleConflict, markShown } from '@/api/errors'
import type { Page } from '@/api/types'
import type { EditorGroup } from '@/components/editorGroups'
import type { EditorFieldsHandle, RecordForm } from '@/composables/useRecordEditor'
import { useUnsavedForm } from '@/composables/useUnsavedForm'
import { listQuery, parseReviewQuery, reviewQuery, windowAt } from './reviewQuery'

export interface ReviewOptions<Row> {
  /** 核对页和列表页的路由名，翻条、返回列表都按名字跳。 */
  routeName: string
  listName: string
  /** 列表的筛选字段，只有它们会从地址栏带进查询。 */
  filterKeys: readonly string[]
  /** 编辑表单的分组；只看、不在这里编辑的页面不传。 */
  groups?: readonly EditorGroup[]
  get: (id: string) => Promise<Row>
  /** 按筛选和位置找相邻的那一条：只用到 id，列表行和详情可以是不同的类型。 */
  list: (params: Record<string, unknown>) => Promise<Page<{ id: string }>>
  /** 由调用方带上版本号等额外字段，和列表页编辑抽屉的保存一致。不传就不能编辑。 */
  update?: (row: Row, form: RecordForm) => Promise<Row>
  /** 有没有编辑权限：列表点「编辑」进来（地址栏带 edit=1）时据此直接打开编辑。 */
  canEdit?: () => boolean
}

const STALE_TEXT = '这条记录刚被别人改过，你的修改还在。复制需要保留的内容后点「取消」，会载入最新内容再改。'

/** 地址栏里不影响取哪条记录的参数：只是「打开就编辑」的标记。 */
function withoutEdit(query: LocationQuery): LocationQuery {
  return Object.fromEntries(Object.entries(query).filter(([key]) => key !== 'edit'))
}

function formText(value: unknown): string {
  if (value === null || value === undefined) return ''
  return typeof value === 'string' ? value : JSON.stringify(value)
}

/**
 * 核对页的数据和动作：按地址栏的 ID 取记录，按列表的筛选和位置翻上一条、下一条，
 * 点「编辑」所有分组一起改、一次保存，改了没保存就离开、翻条都要确认。
 */
export function useReviewRecord<Row extends { id: string }>(options: ReviewOptions<Row>) {
  const route = useRoute()
  const router = useRouter()
  const context = computed(() => parseReviewQuery(route.query, options.filterKeys))
  const id = computed(() => String(route.params.id ?? ''))

  const record: ShallowRef<Row | null> = shallowRef(null)
  const loading = ref(false)
  const loadError = ref('')
  const total = ref<number | null>(null)
  const moving = ref(false)
  let ticket = 0
  /**
   * 翻条、标完接着看下一条时，找那一条的那次查询已经数过筛选结果的总数：换过去后只取记录，不再数一遍。
   * 每数一次都是对整个筛选结果计数，几百万行时最贵的就是它。只给紧接着加载的那一条用，用过即清。
   */
  let knownTotal: { id: string; position: number | null; total: number } | null = null

  const pageAt = (position: number) => ({ ...context.value.filters, page: position + 1, page_size: 1 })

  // 整条一起编辑：草稿放所有分组的字段，一次保存。
  const editing = ref(false)
  const draft = reactive<RecordForm>({})
  const saving = ref(false)
  const saveError = ref('')
  const stale = ref(false)
  const fields = ref<EditorFieldsHandle>()
  const guard = useUnsavedForm(editing, () => ({ ...draft }), saving)
  onBeforeRouteUpdate(guard.canLeave)

  /** 地址栏这一条，以及它所在筛选结果的总数（从列表点进来时才有位置）。 */
  async function fetchCurrent(): Promise<[Row, number | null]> {
    const position = context.value.position
    const known = knownTotal
    knownTotal = null
    if (known && known.id === id.value && known.position === position) return [await options.get(id.value), known.total]
    const [row, page] = await Promise.all([
      options.get(id.value),
      position === null ? Promise.resolve(null) : options.list(pageAt(position)),
    ])
    return [row, page ? page.total : null]
  }

  function loadFailed(error: unknown) {
    record.value = null
    loadError.value = isApiError(error) && error.status === 404
      ? '这条记录不存在或已删除'
      : errorMessage(error, '加载失败，请重试')
  }

  async function load() {
    const current = ++ticket
    loading.value = true
    loadError.value = ''
    editing.value = false
    let loaded = false
    try {
      const [row, count] = await fetchCurrent()
      if (current !== ticket) return
      record.value = row
      total.value = count
      loaded = true
    } catch (error) {
      if (current === ticket) loadFailed(error)
    } finally {
      if (current === ticket) loading.value = false
    }
    // 加载完才按链接打开编辑：加载中不让编辑（见 ready）。
    if (loaded && current === ticket) await openEditorFromLink()
  }
  // 去掉 edit=1 时地址变了但还是同一条，不重新加载，免得刚打开的编辑又被关上。
  const loadKey = computed(() => route.name === options.routeName ? JSON.stringify([id.value, withoutEdit(route.query)]) : '')
  watch(loadKey, (key) => {
    if (key) void load()
  }, { immediate: true })

  /**
   * 页面上的记录就是地址栏这一条、而且没在加载：翻条后新记录回来之前，页面还显示着上一条，
   * 这时点「编辑」「核对无误」会拿上一条的内容去改下一条（版本号对得上，照样保存成功）。
   */
  const ready = computed(() => record.value !== null && record.value.id === id.value && !loading.value)

  const position = computed(() => context.value.position)
  const hasPrev = computed(() => position.value !== null && position.value > 0)
  const hasNext = computed(() => position.value !== null && total.value !== null && position.value + 1 < total.value)

  /** 换到 at 位置上的这一条；count 是刚查到的筛选结果总数，换过去不用再数。 */
  async function open(row: { id: string }, at: number, count: number) {
    knownTotal = { id: row.id, position: at, total: count }
    await router.replace({
      name: options.routeName,
      params: { id: row.id },
      query: reviewQuery(context.value.filters, at, context.value.pageSize),
    })
    // 换过去时加载已经用掉了它；没换成（如有未保存的修改、用户留在原页）就作废，不留给以后。
    knownTotal = null
  }

  /** 重新取这一条（如标完状态后停在原页），总数用刚查到的，不再数。 */
  async function reload(count: number) {
    knownTotal = { id: id.value, position: position.value, total: count }
    await load()
  }

  async function move(delta: number) {
    if (position.value === null || moving.value) return
    moving.value = true
    try {
      const target = position.value + delta
      const page = await options.list(pageAt(target))
      total.value = page.total
      const row = page.items[0]
      if (row) await open(row, target, page.total)
      else ElMessage.info('筛选结果有变化，这个位置已经没有记录')
    } catch (error) {
      ElMessage.error(errorMessage(error, '没能打开这一条，请重试'))
    } finally {
      moving.value = false
    }
  }

  /**
   * 当前这条处理完（如标为人工验证）后接着看下一条。它若因此出了筛选范围，
   * 后面的记录会补到同一位置上；否则往后挪一条。返回 false 表示已经是最后一条，停在原页。
   * 一次查询同时取到这个位置和下一个位置（windowAt），只数一次总数。
   */
  async function advance(): Promise<boolean> {
    const at = position.value
    if (at === null) {
      await load()
      return false
    }
    const span = windowAt(at)
    const page = await options.list({ ...context.value.filters, page: span.page, page_size: span.size })
    total.value = page.total
    const here = page.items[at - span.offset]
    const after = page.items[at - span.offset + 1]
    if (here && here.id !== id.value) {
      await open(here, at, page.total)
      return true
    }
    if (here && after) {
      await open(after, at + 1, page.total)
      return true
    }
    await reload(page.total)
    return false
  }

  function backToList() {
    void router.push({ name: options.listName, query: listQuery(context.value) })
  }

  function formOf(row: Row): RecordForm {
    const values = row as Record<string, unknown>
    return Object.fromEntries((options.groups ?? []).flatMap(group => group.fields.map(field => [field.key, formText(values[field.key])])))
  }

  function startEdit() {
    if (!ready.value || !record.value || editing.value || !options.update) return
    for (const key of Object.keys(draft)) delete draft[key]
    Object.assign(draft, formOf(record.value))
    saveError.value = ''
    stale.value = false
    // 先填好草稿再打开：未保存保护在打开的那一刻记下基线。
    editing.value = true
  }

  // 列表点「编辑」进来：先把 edit=1 从地址栏去掉（刷新、翻条不再自动进编辑），有权限再打开。
  async function openEditorFromLink() {
    if (route.query.edit !== '1') return
    await router.replace({ name: options.routeName, params: route.params, query: withoutEdit(route.query) })
    if (options.canEdit?.()) startEdit()
  }

  async function cancelEdit() {
    await guard.close()
    if (!editing.value && stale.value) {
      stale.value = false
      await load()
    }
  }

  async function saveEdit() {
    const row = record.value
    const update = options.update
    if (!row || !update || saving.value || row.id !== id.value) return
    saveError.value = ''
    if (fields.value && !await fields.value.validate()) return
    saving.value = true
    try {
      record.value = await update(row, { ...formOf(row), ...draft })
      guard.markSaved()
      editing.value = false
      ElMessage.success('已保存')
    } catch (error) {
      if (isStaleConflict(error)) {
        markShown(error)
        stale.value = true
        saveError.value = STALE_TEXT
      } else {
        saveError.value = errorMessage(error, '保存失败，请检查后重试')
      }
    } finally {
      saving.value = false
    }
  }

  return {
    record,
    ready,
    loading,
    loadError,
    load,
    total,
    position,
    hasPrev,
    hasNext,
    moving,
    move,
    advance,
    backToList,
    editing,
    draft,
    saving,
    saveError,
    fields,
    dirty: guard.dirty,
    startEdit,
    cancelEdit,
    saveEdit,
  }
}
