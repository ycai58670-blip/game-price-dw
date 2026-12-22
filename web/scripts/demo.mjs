// 仅在显式演示构建时使用。示例 ID 只用于离线关联，不可用于真实查价。
const catalog = [
  [1091500, '赛博朋克 2077', 'Cyberpunk 2077', 59.99, 23.99, 94.2, 87],
  [
    1174180,
    '荒野大镖客：救赎 2',
    'Red Dead Redemption 2',
    59.99,
    19.79,
    92.8,
    92,
  ],
  [1245620, '艾尔登法环', 'Elden Ring', 59.99, 35.99, 90.5, 94],
  [1145360, '哈迪斯', 'Hades', 24.99, 9.99, 89.6, 98],
  [292030, '巫师 3：狂猎', 'The Witcher 3: Wild Hunt', 39.99, 7.99, 88.9, 96],
  [870780, '控制：终极版', 'Control Ultimate Edition', 39.99, 11.99, 85.3, 88],
  [1086940, '博德之门 3', 'Baldur’s Gate 3', 59.99, 44.99, 83.5, 96],
  [1623730, '幻兽帕鲁', 'Palworld', 29.99, 22.49, 80.2, 91],
]
export function sample() {
  const stores = ['Steam', 'GOG', 'Humble Store', 'Fanatical'].map(
    (name, i) => ({ id: String(i + 1), name }),
  )
  const deals = [],
    history = []
  catalog.forEach(
    ([game_id, title_zh, name, original, min, score, rating], i) => {
      for (let j = 0; j < 3; j++) {
        const store_id = String(((i + j + 1) % 4) + 1),
          price = +(min + 3 * j).toFixed(2)
        deals.push({
          game_id,
          title_zh,
          name,
          price,
          original,
          score: score - j * 2,
          steam_rating_pct: rating,
          bayesian_rating: Math.max(0, rating - 1.5),
          rating_count: 1800 + i * 730,
          is_on_sale: price < original,
          store_count: 3,
          cross_store_saving_usd: 6,
          store_id,
          image: 'images/' + game_id + '.jpg',
          deal_id: game_id + '-' + store_id,
        })
        const prices = [
          original,
          original,
          0.78 * original,
          0.78 * original,
          price * 0.87,
          price * 0.87,
          original,
          original,
          0.74 * original,
          0.74 * original,
          price,
          price,
        ]
        prices.forEach((p, k) =>
          history.push({
            game_id,
            store_id,
            price: +p.toFixed(2),
            date: '2026-12-' + (10 + k),
          }),
        )
      }
    },
  )
  return {
    deals,
    history,
    stores,
    metadata: { snapshot_date: '2026-12-21' },
    market: {},
  }
}
