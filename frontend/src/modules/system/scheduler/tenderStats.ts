import type { ScheduledRun } from '@/api/scheduler'

/** 招中标统计同步的任务编码，和 tender-service 的 app.application.scheduled_jobs.TENDER_STATS 一致。 */
export const TENDER_STATS_JOB = 'tender_stats'

/** 一次同步的结果写成一句话；还没有结果（排队、失败）返回空串。数的是「招标 / 中标 × 采集日」，一天两张表算两个。 */
export function tenderStatsResultText(result: ScheduledRun['result']): string {
  if (result?.recent === undefined) return ''
  if (!result.date_to) return '源库还没有数据，没有可统计的采集日'
  const parts = [
    result.recent ? `最近 ${result.recent} 个` : '',
    result.signal ? `已通过表有变动 ${result.signal} 个` : '',
    result.backfill ? `首次回填 ${result.backfill} 个` : '',
    result.rotation ? `轮换重算历史 ${result.rotation} 个` : '',
  ].filter(Boolean)
  return `重算 ${result.days_synced ?? 0} 个（招标 / 中标 × 采集日）：${parts.join('，') || '无'} · 统计表覆盖 ${result.date_from} 至 ${result.date_to}`
}

/** 执行记录一行的结果：有结果写结果，失败写原因。 */
export function tenderStatsRunText(row: Pick<ScheduledRun, 'result' | 'error_message'>): string {
  return tenderStatsResultText(row.result) || row.error_message || '—'
}

/** 调度列表「数据进度」：统计表算到哪天。 */
export function tenderStatsProgress(run: ScheduledRun | null): string {
  const until = run?.result?.recent === undefined ? undefined : run.result.date_to
  return until ? `统计到 ${until}` : '—'
}
