export const BV_PATTERN = /^BV[a-zA-Z0-9]{10}$/i

export function normalizeBv(value: string) {
  const code = value.trim()
  return BV_PATTERN.test(code) ? 'BV' + code.slice(2) : ''
}

export function videoUrl(bv: string, page = 1) {
  return 'https://www.bilibili.com/video/' + bv + '/' + (page > 1 ? '?p=' + page : '')
}

// Recover a usable address immediately, even when the metadata service is offline.
export function parseVideoInput(input: string) {
  const raw = input.trim()
  const link = raw.match(/(?<![a-zA-Z0-9._/@-])(?:https?:\/\/)?(?:(?:(?:www|m)\.)?bilibili\.com|b23\.tv|bili2233\.cn)\/[^\s<>"'，。！？【】]+/i)
  let code = raw
  let page = 1
  let short = false
  if (link) {
    const value = link[0].replace(/[)）\]】,.;]+$/, '')
    const url = new URL(/^https?:\/\//i.test(value) ? value : 'https://' + value)
    const part = url.searchParams.get('p') || ''
    if (/^[1-9]\d{0,3}$/.test(part)) page = Number(part)
    short = ['b23.tv', 'bili2233.cn'].includes(url.hostname) && /^\/[\w-]{1,64}\/?$/.test(url.pathname)
    code = url.pathname.match(/^\/video\/([A-Za-z0-9]+)\/?$/i)?.[1] || ''
  }
  const bv = normalizeBv(code)
  if (!bv && !short && !/^av[1-9]\d{0,17}$/i.test(code)) return null
  const shareTitle = raw.match(/【(.{1,255})】/)?.[1].trim() || ''
  return { bv, page, url: bv ? videoUrl(bv, page) : '', shareTitle }
}
