import { clean } from './model'
const cache = new Map()
function memo(key, duration, load) {
  const hit = cache.get(key)
  if (hit && Date.now() - hit.at < duration) return hit.promise
  const promise = load().catch((e) => {
    cache.delete(key)
    throw e
  })
  cache.set(key, { at: Date.now(), promise })
  if (cache.size > 90) cache.delete(cache.keys().next().value)
  return promise
}
export const feed = (file) =>
  memo(file, Infinity, async () => {
    if (window.__OFFLINE__) {
      const value = window.__OFFLINE__.feeds[file]
      if (!value) throw Error('缺少演示数据')
      return value
    }
    const response = await fetch(
      import.meta.env.BASE_URL + 'feeds/' + file + '.json',
    )
    if (!response.ok) throw Error('数据暂时不可用，请刷新重试')
    return response.json()
  })
async function query(params) {
  const key = 'games?' + new URLSearchParams(params)
  return memo(key, 60000, async () => {
    const r = await fetch('https://www.cheapshark.com/api/1.0/' + key, {
      signal: AbortSignal.timeout(12000),
    })
    if (!r.ok)
      throw Error(
        r.status === 429 ? '请求频繁，请稍后再试' : '暂时无法连接报价服务',
      )
    return { payload: await r.json(), at: Date.now() }
  })
}
export async function lookup(term) {
  const { payload } = await query({ title: term, limit: 30 })
  if (!Array.isArray(payload)) throw Error('查询返回异常')
  return payload
    .filter((r) => /^\d+$/.test(r.gameID) && r.external)
    .map((r) => ({
      id: String(r.gameID),
      name: r.external,
      english: r.external,
      image: r.thumb,
    }))
}
export async function liveGame(id, names) {
  const { payload, at } = await query({ id })
  if (!payload.info?.title || !Array.isArray(payload.deals))
    throw Error('暂无有效报价')
  const info = {
    id,
    name: payload.info.title,
    english: payload.info.title,
    image: payload.info.thumb,
  }
  const offers = payload.deals
    .map((d) => clean({ ...d, game_id: id, title: info.name }, names))
    .sort((a, b) => a.price - b.price)
  return { info, offers, at, low: payload.cheapestPriceEver }
}
