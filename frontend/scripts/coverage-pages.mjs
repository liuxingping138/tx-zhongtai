// 单测覆盖率分开打印：.ts 有下限（vite.config.ts 的 thresholds），.vue 页面先只统计、不设下限。
// 页面按未覆盖行数从多到少列出，给补挂载测试排先后。参数是列出几个页面（默认 30）。
import { readFileSync } from 'node:fs'

const LIMIT = Number(process.argv[2] ?? 30)
const summary = JSON.parse(readFileSync(new URL('../coverage/coverage-summary.json', import.meta.url), 'utf8'))
const files = Object.entries(summary)
  .filter(([file]) => file !== 'total')
  .map(([file, data]) => ({
    file: file.slice(file.indexOf('/src/') + 1),
    lines: data.lines.total,
    covered: data.lines.covered,
    branches: data.branches,
  }))

function line(label, group) {
  const lines = group.reduce((sum, item) => sum + item.lines, 0)
  const covered = group.reduce((sum, item) => sum + item.covered, 0)
  const branches = group.reduce((sum, item) => sum + item.branches.total, 0)
  const hit = group.reduce((sum, item) => sum + item.branches.covered, 0)
  const pct = (part, whole) => ((part / (whole || 1)) * 100).toFixed(1)
  console.log(`${label}：${group.length} 个文件，行 ${pct(covered, lines)}%（${covered}/${lines}），分支 ${pct(hit, branches)}%`)
}

const pages = files.filter((item) => item.file.endsWith('.vue'))
line('.ts（有下限）', files.filter((item) => item.file.endsWith('.ts')))
line('.vue 页面（只统计）', pages)
console.log(`.vue 页面有测试碰到的：${pages.filter((page) => page.covered > 0).length} 个`)
for (const page of pages.sort((a, b) => b.lines - b.covered - (a.lines - a.covered)).slice(0, LIMIT)) {
  const pct = ((page.covered / (page.lines || 1)) * 100).toFixed(0)
  console.log(`  ${String(page.lines - page.covered).padStart(4)} 行未覆盖 ${pct.padStart(3)}%  ${page.file}`)
}
