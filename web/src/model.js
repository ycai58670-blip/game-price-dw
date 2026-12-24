export const keys = ['score', 'free', 'cheap', 'discount']

export const money = (value) =>
  value == null || !Number.isFinite(Number(value))
    ? '\u2014'
    : '$' + Number(value).toFixed(2)

export const num = (value) =>
  value == null || String(value).trim() === '' || !Number.isFinite(Number(value))
    ? null
    : Number(value)

export const pick = (row, ...fieldNames) =>
  fieldNames.map((field) => row?.[field]).find((value) => value != null && value !== '')

export const array = (value, ...fieldNames) =>
  Array.isArray(value)
    ? value
    : (fieldNames.map((field) => value?.[field]).find(Array.isArray) ?? [])

export const game = (row) => String(pick(row, 'game_id', 'gameID', 'gameId') ?? '')

export const store = (row) =>
  String(pick(row, 'store_id', 'storeID', 'storeId') ?? '')

export const price = (row) =>
  num(pick(row, 'sale_price_usd', 'price', 'sale_price', 'salePrice', 'price_usd'))

export const stamp = (row) =>
  String(pick(row, 'snapshot_date', 'date', 'observed_at', 'snapshot_at') ?? '')

export const shard = (id) => String(Number(BigInt(id) % 256n)).padStart(3, '0')

function isTrue(value) {
  return value === true || value === 1 || value === '1' || value === 'true'
}

// Only expose a source link when the export supplied a platform-specific URL.
export function ratingSourceUrl(value, platform) {
  try {
    const u = new URL(value)
    if (u.protocol !== 'https:' || u.username || u.password || u.port || u.search) return null
    if (platform === 'steam' && u.hostname === 'store.steampowered.com' &&
      /^\/app\/[1-9][0-9]*\/$/.test(u.pathname) && (!u.hash || u.hash === '#app_reviews_hash')) return u.href
    if (platform === 'metacritic' && ['www.metacritic.com', 'metacritic.com'].includes(u.hostname) &&
      /^\/game\/[a-zA-Z0-9][a-zA-Z0-9_-]*\/$/.test(u.pathname) && !u.hash) return u.href
    if (platform === 'rawg' && u.hostname === 'rawg.io' &&
      /^\/games\/[a-zA-Z0-9][a-zA-Z0-9_-]*\/?$/.test(u.pathname) && !u.hash) return u.href
  } catch {}
  return null
}

export function clean(row, names = {}) {
  const id = game(row)
  const sid = store(row)
  const currentPrice = price(row)
  const title = pick(row, 'game_title', 'name', 'title', 'game_name', 'external')

  if (!/^\d+$/.test(id) || !/^\d+$/.test(sid) || !title || currentPrice == null || currentPrice < 0) {
    throw Error('报价缺少有效的游戏、商店或价格信息。')
  }

  const original = num(
    pick(
      row,
      'retail_price_usd',
      'original',
      'normalPrice',
      'retailPrice',
      'normal_price_usd',
      'normal_price',
      'retail_price',
    ),
  )
  const steam = String(pick(row, 'steam_app_id', 'steamAppID', 'steamAppId') ?? '')
  const discount = num(
    pick(row, 'discount_pct', 'discount', 'savings', 'savings_pct', 'discount_percent'),
  )

  return {
    id,
    sid,
    name: pick(row, 'title_zh', 'name_zh') || title,
    english: title,
    deal: String(pick(row, 'deal_id', 'dealID', 'dealId') ?? ''),
    store: pick(row, 'store_name', 'store', 'storeName') || names[sid] || '商店 ' + sid,
    price: currentPrice,
    original,
    score: num(pick(row, 'deal_value_index', 'score')),
    playerRating: num(
      pick(row, 'steam_rating_pct', 'steamRatingPercent', 'raw_steam_rating_pct'),
    ),
    ratingCount: num(pick(row, 'steam_rating_count', 'rating_count', 'steamRatingCount')),
    rating: num(pick(row, 'bayesian_rating', 'bayesian_score', 'bayesian_rating_pct')),
    metacritic: num(pick(row, 'metacritic_score', 'metacriticScore')),
    steamSourceUrl: ratingSourceUrl(row.steam_source_url, 'steam'),
    metacriticSourceUrl: ratingSourceUrl(row.metacritic_source_url, 'metacritic'),
    scoreStore:
      pick(row, 'score_store_name', 'store_name', 'store', 'storeName') || names[sid] || sid,
    scoreDate: stamp(row),
    discount: discount ?? (original > 0 ? 100 * (1 - currentPrice / original) : null),
    saving: original == null ? null : Math.max(0, original - currentPrice),
    isOnSale: isTrue(pick(row, 'is_on_sale', 'isOnSale')),
    recentLow: isTrue(pick(row, 'is_recent_low', 'recent_low')),
    storeCount: num(pick(row, 'store_count', 'listed_store_cnt')),
    crossStoreSaving: num(pick(row, 'cross_store_saving_usd', 'cross_store_spread_usd')),
    image:
      pick(row, 'image', 'thumb', 'thumbnail', 'thumb_url', 'image_url') ||
      (/^\d+$/.test(steam)
        ? 'https://cdn.cloudflare.steamstatic.com/steam/apps/' + steam + '/header.jpg'
        : ''),
  }
}

function compareRating(a, b) {
  if (a.rating == null && b.rating != null) return 1
  if (a.rating != null && b.rating == null) return -1
  return (b.rating ?? 0) - (a.rating ?? 0)
}

function stableTieBreak(a, b) {
  return a.id.localeCompare(b.id) || a.sid.localeCompare(b.sid)
}

export function rank(rows, key, limit = 100) {
  const candidates = rows.filter((deal) => {
    if (key === 'score') return deal.score != null
    if (key === 'free') return deal.price === 0 && deal.original > 0 && deal.isOnSale
    if (key === 'cheap') return deal.price > 0 && deal.price <= 5
    if (key === 'discount') return deal.price > 0 && deal.discount != null && deal.original > 0
    return false
  })

  candidates.sort((a, b) => {
    if (key === 'free') {
      return b.original - a.original || compareRating(a, b) || stableTieBreak(a, b)
    }
    if (key === 'cheap') {
      return compareRating(a, b) || a.price - b.price || stableTieBreak(a, b)
    }
    if (key === 'discount') {
      return b.discount - a.discount || b.saving - a.saving || stableTieBreak(a, b)
    }
    return b.score - a.score || a.price - b.price || stableTieBreak(a, b)
  })

  const seen = new Set()
  return candidates.filter((deal) => !seen.has(deal.id) && seen.add(deal.id)).slice(0, limit)
}

export function redirect(deal) {
  let id = deal
  try {
    id = decodeURIComponent(deal)
  } catch {}
  return 'https://www.cheapshark.com/redirect?dealID=' + encodeURIComponent(id)
}

export const searchKey = (value) =>
  String(value)
    .normalize('NFKC')
    .toLowerCase()
    .replace(/[\s\u2013\u2014\u2122\u00ae:.-]/g, '')

export function localMatches(rows, query) {
  const normalized = searchKey(query)
  if (!normalized) return []

  return rows
    .map((row) => [
      row,
      Math.min(
        ...[row.name, row.english].map((value) => {
          const candidate = searchKey(value)
          return candidate === normalized
            ? 0
            : candidate.startsWith(normalized)
              ? 1
              : candidate.includes(normalized)
                ? 2
                : 3
        }),
      ),
    ])
    .filter(([, match]) => match < 3)
    .sort((a, b) => a[1] - b[1])
    .map(([row]) => row)
}
