import type { AxiosResponse } from 'axios'

import type { ImportResult, ImportStage } from '@/api/excelImport'
import type {
  KnowledgeOpLogItem,
  ThinktankBaseItem,
  ThinktankFavoriteResult,
  ThinktankPreviewInfo,
} from '@/api/thinktank'
import type { Page } from '@/api/types'
import type { DataColumn } from '@/components/dataColumns'
import type { EditorGroup } from '@/components/editorGroups'
import type { ExtraStatusTag, SharedMetaFieldSpec, SummaryFact } from './metaFieldSpec'
import type { ThinktankFilterDef } from './ThinktankFilterGrid.vue'

/** 码表、筛选候选值里取到的可选值，按字段名；取不到的字段用各库自己的兜底枚举。 */
export type DynamicOptions = Record<string, readonly string[] | undefined>
export type FormValues = Record<string, string | string[]>

/**
 * 报告库、方案库的页面（列表、预览、上传）共用一套组件，两个库不同的只有这里这些：
 * 名称、路由、字段定义和接口。资料库另有数据范围、PDF 阅读器等，页面单独写，只共用卡片类组件。
 */
export interface LibraryConfig<T extends ThinktankBaseItem> {
  key: 'reports' | 'proposals'
  /** 报告 / 方案：提示语里称呼一条记录 */
  noun: string
  /** 报告库 / 方案库 */
  title: string
  hint: string
  /** IAM 资源编码，也是审计模块 */
  resource: string
  /** 列表路由，详情是 `${path}/:id`，筛选候选值、导出接口也挂在它下面 */
  path: string
  nameKey: keyof T & string
  typeKey: keyof T & string
  /** 编辑和上传表单里取码表候选值的字段 */
  optionKeys: readonly string[]
  /** 多选字段：表单里是数组，提交时按 | 拼成一列 */
  multiKeys: readonly string[]
  fields: {
    filterKeys: readonly string[]
    filterDefs: readonly ThinktankFilterDef[]
    tableColumns: DataColumn[]
    summaryKeys: string[]
    systemColumns: DataColumn[]
    editorGroups: EditorGroup[]
    metaSpecs: (options: DynamicOptions) => Record<string, SharedMetaFieldSpec[]>
    facts: (item: T, formatTime: (value: string) => string) => SummaryFact[]
    /** 编辑保存时全部校验；上传时名称可以空着（用文件名），其余有一条错就拦下 */
    validate: (values: FormValues) => Record<string, string>
    extraTag?: (item: T) => ExtraStatusTag | null
  }
  api: {
    list: (params: Record<string, unknown>) => Promise<Page<T>>
    preview: (id: string) => Promise<{ item: T; preview: ThinktankPreviewInfo }>
    contentBlob: (id: string, signal?: AbortSignal) => Promise<AxiosResponse<Blob>>
    download: (id: string) => Promise<AxiosResponse<Blob>>
    favorite: (id: string) => Promise<ThinktankFavoriteResult>
    unfavorite: (id: string) => Promise<ThinktankFavoriteResult>
    logs: (id: string, params?: { page?: number; page_size?: number }) => Promise<Page<KnowledgeOpLogItem>>
    update: (id: string, payload: Record<string, unknown> & { version: number }) => Promise<T>
    remove: (id: string) => Promise<unknown>
    upload: (file: File, metadata: Record<string, string>) => Promise<T>
    uploadTags: (file: File, onProgress?: (percent: number, stage: ImportStage) => void) => Promise<ImportResult>
    exportUndefined: () => Promise<AxiosResponse<Blob>>
  }
}

export function itemName<T extends ThinktankBaseItem>(config: LibraryConfig<T>, item: T): string {
  return String(item[config.nameKey] ?? '')
}

export function detailPath(config: { path: string }, id: string): string {
  return `${config.path}/${encodeURIComponent(id)}`
}

/** 取回来的筛选候选值里挑出表单要用的那几个字段。 */
export function pickOptions(
  keys: readonly string[],
  get: (key: string) => readonly string[] | undefined,
): DynamicOptions {
  return Object.fromEntries(keys.map(key => [key, get(key)]))
}
