/** 拼进 ECharts tooltip 等 innerHTML 的业务文本先转义：省份、网站名这类值来自导入，可能带标签。 */
export function escapeHtml(text: string): string {
  return text.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;').replace(/'/g, '&#39;')
}
