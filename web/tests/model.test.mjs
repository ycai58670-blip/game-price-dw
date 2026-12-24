import test from 'node:test'
import assert from 'node:assert/strict'
import { clean, keys, rank, localMatches, redirect, shard } from '../src/model.js'

const row = {
  game_id: 8,
  store_id: '1',
  game_title: 'Hades',
  title_zh: '哈迪斯',
  sale_price_usd: '0',
  normal_price_usd: 10,
  deal_value_index: null,
}

test('zero is a price, unknown scores retain null, and raw and corrected ratings stay separate', () => {
  const deal = clean({
    ...row,
    steam_rating_pct: 91,
    bayesian_rating: 86.75,
  })
  assert.equal(deal.price, 0)
  assert.equal(deal.score, null)
  assert.equal(deal.discount, 100)
  assert.equal(deal.playerRating, 91)
  assert.equal(deal.rating, 86.75)
  assert.throws(() => clean({ ...row, sale_price_usd: null }))
  assert.equal(localMatches([deal], '哈迪斯').length, 1)
  assert.equal(localMatches([deal], 'hades').length, 1)
})

test('four rankings use only the intended keys', () => {
  assert.deepEqual(keys, ['score', 'free', 'cheap', 'discount'])
})

test('score ranking deduplicates games and keeps the Top 100', () => {
  const rows = Array.from({ length: 3060 }, (_, i) =>
    clean({
      ...row,
      game_id: i % 1020,
      sale_price_usd: 2,
      deal_value_index: i === 3059 ? null : i,
    }),
  )
  const winners = rank(rows, 'score')
  assert.equal(winners.length, 100)
  assert.equal(winners[0].score, 3058)
  assert.equal(new Set(winners.map((deal) => deal.id)).size, 100)
})

test('free ranking requires a paid original price, zero current price, and active sale', () => {
  const rows = [
    clean({ ...row, game_id: 1, sale_price_usd: 0, normal_price_usd: 59.99, is_on_sale: true }),
    clean({ ...row, game_id: 2, sale_price_usd: 0, normal_price_usd: 0, is_on_sale: true }),
    clean({ ...row, game_id: 3, sale_price_usd: 0, normal_price_usd: 20, is_on_sale: false }),
    clean({ ...row, game_id: 4, sale_price_usd: 1, normal_price_usd: 20, is_on_sale: true }),
  ]
  assert.deepEqual(rank(rows, 'free').map((deal) => deal.id), ['1'])
})

test('low-price ranking sorts rated deals first by Bayesian rating and keeps unrated deals last', () => {
  const rows = [
    clean({ ...row, game_id: 11, sale_price_usd: 5, bayesian_rating: 99 }),
    clean({ ...row, game_id: 12, sale_price_usd: 4, bayesian_rating: 80 }),
    clean({ ...row, game_id: 13, sale_price_usd: 4, bayesian_rating: 95 }),
    clean({ ...row, game_id: 14, sale_price_usd: 5.01, bayesian_rating: 100 }),
    clean({ ...row, game_id: 15, sale_price_usd: 1 }),
  ]
  assert.deepEqual(rank(rows, 'cheap').map((deal) => deal.id), ['11', '13', '12', '15'])
})

test('discount ranking excludes free deals and breaks ties by saved dollars', () => {
  const rows = [
    clean({ ...row, game_id: 21, sale_price_usd: 5, normal_price_usd: 10, discount_pct: 50 }),
    clean({ ...row, game_id: 22, sale_price_usd: 50, normal_price_usd: 100, discount_pct: 50 }),
    clean({ ...row, game_id: 23, sale_price_usd: 0, normal_price_usd: 10, discount_pct: 100 }),
  ]
  assert.deepEqual(rank(rows, 'discount').map((deal) => deal.id), ['22', '21'])
})

test('cross-store and recent-low fields are retained as explicit attributes', () => {
  const deal = clean({
    ...row,
    sale_price_usd: 4.99,
    store_count: 2,
    cross_store_saving_usd: 7.5,
    is_recent_low: true,
  })
  assert.equal(deal.storeCount, 2)
  assert.equal(deal.crossStoreSaving, 7.5)
  assert.equal(deal.recentLow, true)
})

test('redirect encoding and history bucket', () => {
  assert.equal(redirect('a%2Bb%3D'), redirect('a+b='))
  assert.equal(shard('257'), '001')
})

test('rating source URLs are independent of the quote store and reject arbitrary external URLs', async () => {
  const { ratingSourceUrl } = await import('../src/model.js')
  const steam = 'https://store.steampowered.com/app/123/#app_reviews_hash'
  const meta = 'https://www.metacritic.com/game/hades/'
  const rawg = 'https://rawg.io/games/hades'
  const d = clean({ ...row, store_name: 'Epic Games Store', steam_source_url: steam, metacritic_source_url: meta })
  assert.equal(d.steamSourceUrl, steam)
  assert.equal(d.metacriticSourceUrl, meta)
  assert.equal(ratingSourceUrl(rawg, 'rawg'), rawg)
  assert.equal(ratingSourceUrl('https://rawg.io.evil.test/games/hades', 'rawg'), null)
  assert.equal(ratingSourceUrl('javascript:alert(1)', 'steam'), null)
  assert.equal(ratingSourceUrl('https://www.metacritic.com/game/hades/?redirect=evil', 'metacritic'), null)
  assert.equal(ratingSourceUrl(undefined, 'metacritic'), null)
})
