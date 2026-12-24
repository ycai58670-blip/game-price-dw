import fs from 'node:fs'
import path from 'node:path'
import {
  array,
  clean,
  game,
  store,
  stamp,
  price,
  shard,
  rank,
  keys,
  pick,
  num,
} from '../src/model.js'
import { sample } from './demo.mjs'
const demo = process.argv.includes('--demo')
const input = path.resolve(process.env.DEALSCOPE_DATA || 'public/data')
const output = demo ? '.demo' : '.feeds'
const read = (key, fallback) => {
  const file = path.join(input, key + '.json')
  if (!fs.existsSync(file)) {
    if (fallback !== undefined) return fallback
    throw Error(
      '缺少 ' +
        file +
        '。将数仓 JSON 放入 public/data，或使用 npm run demo 预览。',
    )
  }
  return JSON.parse(fs.readFileSync(file, 'utf8').replace(/^\uFEFF/, ''))
}
const readRawg = () => {
  try { return read('rawg', null) }
  catch { console.warn('RAWG metadata unavailable; continuing price-only build'); return null }
}
const source = demo
  ? sample()
  : {
      deals: read('deals'),
      metadata: read('metadata'),
      stores: read('stores', []),
      history: read('history', []),
      market: read('market', {}),
      rawg: readRawg(),
    }
const names = {}
for (const s of array(source.stores, 'stores', 'rows', 'records', 'data'))
  names[store(s) || s.id] = s.name || s.store_name || s.storeName
const raw = array(source.deals, 'deals', 'rows', 'records', 'data', 'quotes')
if (!raw.length) throw Error('缺少有效报价，停止构建。请检查 deals.json')
const quotes = raw.map((d) => clean(d, names))
const ids = quotes.map((d) => d.deal).filter(Boolean)
if (ids.length !== new Set(ids).size)
  throw Error('存在重复 deal_id，请检查是否混入多批数据')
const catalog = new Map(),
  shops = new Map(),
  detail = {},
  history = {}
for (const d of quotes) {
  names[d.sid] = d.store
  if (!catalog.has(d.id) || catalog.get(d.id).price > d.price)
    catalog.set(d.id, d)
  shops.set(d.store, 1 + (shops.get(d.store) || 0))
  ;((detail[shard(d.id)] ??= {})[d.id] ??= []).push(d)
}
let skipped = 0,
  points = 0
function addHistory(r, group) {
  const id = game(r) || group,
    sid = store(r),
    date = stamp(r),
    p = price(r)
  if (
    !/^\d+$/.test(id || '') ||
    !/^\d+$/.test(sid) ||
    p == null ||
    p < 0 ||
    !/^\d{4}-\d{2}-\d{2}/.test(date) ||
    !Number.isFinite(Date.parse(date))
  ) {
    skipped++
    return
  }
  ;((history[shard(id)] ??= {})[id] ??= []).push({
    sid,
    date,
    price: p,
    store: names[sid] || r.store_name || '商店 ' + sid,
  })
  points++
}
const flat = array(
  source.history,
  'history',
  'rows',
  'records',
  'prices',
  'data',
)
if (flat.length) flat.forEach((r) => addHistory(r))
else
  for (const [k, v] of Object.entries(
    source.history.history ?? source.history.by_game ?? source.history,
  )) {
    if (/^\d+$/.test(k))
      array(v, 'records', 'history', 'rows', 'prices').forEach((r) =>
        addHistory(r, k),
      )
  }
if (skipped || (!points && Object.keys(source.history).length))
  console.warn(
    '历史记录未全部适配，已跳过无明确游戏、商店或日期的记录。请核查 history.json 的字段和结构。',
  )
const boards = Object.fromEntries(
  keys.map((key) => [key, rank(quotes, key, key === 'cheap' ? Infinity : 100)]),
)
const top = (boards.score.length ? boards.score : boards.cheap).slice(0, 4)
const usedFeaturedGames = new Set()
function takeFeatured(rows) {
  const withArtwork = rows.filter((deal) => deal.image)
  const ordered = [...withArtwork, ...rows.filter((deal) => !deal.image)]
  const chosen = ordered.find((deal) => !usedFeaturedGames.has(deal.id))
  if (chosen) usedFeaturedGames.add(chosen.id)
  return chosen
}
function cheapestPerGame(rows) {
  const cheapest = new Map()
  for (const deal of rows) {
    const current = cheapest.get(deal.id)
    if (!current || deal.price < current.price || (deal.price === current.price && deal.sid < current.sid)) {
      cheapest.set(deal.id, deal)
    }
  }
  return [...cheapest.values()]
}
const crossStoreDeals = cheapestPerGame(quotes)
  .filter((deal) => deal.storeCount >= 2 && deal.crossStoreSaving != null)
  .sort((a, b) => b.crossStoreSaving - a.crossStoreSaving || a.price - b.price || a.id.localeCompare(b.id))
const freeFeatured = takeFeatured(boards.free)
const discountFallback = freeFeatured ? null : takeFeatured(boards.discount)
const scoreFeatured = takeFeatured(boards.score)
const cheapFeatured = takeFeatured(boards.cheap)
const crossStoreFeatured = takeFeatured(crossStoreDeals)
const featured = [
  scoreFeatured ? { ...scoreFeatured, featureLabel: '综合精选' } : null,
  freeFeatured
    ? { ...freeFeatured, featureLabel: '限时免费' }
    : discountFallback
      ? { ...discountFallback, featureLabel: '超值折扣' }
      : null,
  cheapFeatured ? { ...cheapFeatured, featureLabel: '低价佳作' } : null,
  crossStoreFeatured ? { ...crossStoreFeatured, featureLabel: '跨店优选' } : null,
].filter(Boolean)
const index = Array.from(
  catalog.values(),
  ({ id, name, english, image, price }) => ({
    id,
    name,
    english,
    image,
    price,
  }),
)
// RAWG sidecar is bound to the exact price-export run; never changes ranking input.
const rawgParts = {}
if (source.rawg?.schema === 1 &&
    source.rawg.snapshot_date === source.deals.snapshot_date &&
    source.rawg.run_id === source.deals.run_id &&
    source.rawg.run_id === source.metadata.run_id) {
  for (const [id, item] of Object.entries(source.rawg.games || {})) {
    if (catalog.has(id) && ['PRODUCT', 'BASE_REFERENCE'].includes(item.scope))
      (rawgParts[shard(id)] ??= {})[id] = item
  }
}
const meta = {
  demo,
  date:
    stamp(source.metadata) ||
    stamp(source.deals) ||
    source.metadata.generated_at ||
    '日期未提供',
  names,
  offers: Object.keys(detail),
  rawg: Object.keys(rawgParts),
  history: Object.keys(history),
  counts: [quotes.length, catalog.size, shops.size],
  points,
}
const bins = (key, limits) =>
  limits.map(
    (n, i) =>
      quotes.filter(
        (d) =>
          d[key] != null &&
          d[key] >= n &&
          (limits[i + 1] == null || d[key] < limits[i + 1]),
      ).length,
  )
const daily = array(source.market, 'daily', 'trends', 'daily_trend')
  .map((r) => ({
    date: stamp(r),
    value: num(pick(r, 'quote_count', 'deal_count', 'total_deals')),
  }))
  .filter((x) => x.date && x.value != null)
  .sort((a, b) => a.date.localeCompare(b.date))
const priceBandLabels = ['0-5', '5-10', '10-20', '20-40', '40+']
const priceBandRows = array(source.market, 'price_bands')
const priceBandCounts = new Map(
  priceBandRows.map((row) => [row.label, num(pick(row, 'game_count', 'quote_count', 'count')) ?? 0]),
)
const market = {
  shops: [...shops].sort((a, b) => b[1] - a[1]),
  prices: priceBandRows.length
    ? priceBandLabels.map((label) => priceBandCounts.get(label) || 0)
    : bins('price', [0, 5, 10, 20, 40]),
  discounts: bins('discount', [0, 25, 50, 75]),
  daily,
}
fs.rmSync(output, { recursive: true, force: true })
function write(file, v) {
  const p = path.join(output, 'feeds', file + '.json')
  fs.mkdirSync(path.dirname(p), { recursive: true })
  fs.writeFileSync(p, JSON.stringify(v))
}
write('home', {
  meta,
  top,
  featured,
  byScore: boards.score.length > 0,
  first: boards.score.slice(0, 10),
  total: boards.score.length,
})
write('search', index)
write('comparison', crossStoreDeals)
write('market', market)
for (const [k, v] of Object.entries(boards)) write('ranking/' + k, v)
for (const [k, v] of Object.entries(detail)) write('offers/' + k, v)
for (const [k, v] of Object.entries(history)) write('history/' + k, v)
for (const [k, v] of Object.entries(rawgParts)) write('rawg/' + k, v)
if (demo) fs.cpSync('examples', output + '/images', { recursive: true })
else if (fs.existsSync('public/images'))
  fs.cpSync('public/images', output + '/images', { recursive: true })
console.log(
  demo ? '演示数据' : '快照数据',
  meta.counts,
  '历史观测',
  points,
  '首页数据字节',
  fs.statSync(output + '/feeds/home.json').size,
)
