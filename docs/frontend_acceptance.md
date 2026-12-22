# DealScope 前端真实数据接入验收

## 实现范围

前端继续使用 Vite、React 和现有 CSS/组件布局。未新增后端服务。数据由 `src/transform.py` 在 SQL 执行与 DQ 门禁成功后调用 `src/export_web.py` 生成到 `web/public/data/`。

生成文件包括：

| 文件 | 内容 | 本地记录数 |
|---|---|---:|
| `deals.json` | 最新有效快照的 deal 粒度报价，含 game/deal/store ID、价格、折扣、Steam 评分、CheapShark 评分、贝叶斯评分及 Deal Value Index | 3,060 |
| `stores.json` | 当前启用的商店维度 | 13 个当前报价涉及的启用商店 |
| `market.json` | 当前快照报价数、商店覆盖、平均折扣、已评分报价数、商店/价格/折扣分布 | 1 个汇总对象 |
| `history.json` | DWD 中可用快照的真实价格观测 | 3,060 条，1 个日期 |
| `metadata.json` | run_id、快照日期、来源、报价及历史观测计数 | 1 个对象 |

JSON 当前生成大小约为 deals 1.16 MB、history 0.53 MB、market 1.9 KB、metadata 330 B、stores 747 B。

## 字段映射

| 前端字段 | ADS / DWD 字段 | 口径 |
|---|---|---|
| `game_id` / `gameId` | `dwd_deal_daily_snapshot.game_id` | CheapShark 游戏 ID |
| `deal_id` / `dealId` | `dwd_deal_daily_snapshot.deal_id` | 报价 ID |
| `store_id` / `storeId` | `dwd_deal_daily_snapshot.store_id` | 商店 ID |
| `name` | `game_title` | 游戏标题 |
| `store` | `store_name` | 维表映射名称 |
| `price` | `sale_price_usd` | USD 当前报价 |
| `original` | `normal_price_usd` | USD 原价 |
| `discount` | `discount_pct` | 百分比数值，例如 75.0 表示 75% |
| `rating` | `steam_rating_pct` | 玩家好评率百分比 |
| `rating_count` | `steam_rating_count` | Steam 评价数量 |
| `platform_rating` | `deal_rating` | CheapShark 0–10 评分 |
| `bayesian_rating` | `ads_top_value_deals.bayesian_rating` | 数仓贝叶斯评分 |
| `score` | `ads_top_value_deals.deal_value_index` | 数仓价值指数，不在前端重算 |
| `image` | `steam_app_id` 映射到已存在的本地图像 | 图片文件存在才返回路径，否则为 null |

报价 JSON 是 deal 粒度，不是去重游戏数。不同商店同一游戏有多行，前端使用实际 `game_id`、`deal_id` 和 `store_id`。历史 JSON 仅包含 DWD 实际快照，不合成缺失日期或价格。

## 执行命令与结果

实际执行：

```text
python src/transform.py
python src/transform.py
python -m py_compile src/export_web.py src/transform.py
```

两次 transform 均完成全部 SQL 与 DQ，所有 ERROR 规则 failed_rows 为 0，均生成 10 个 CSV 和 5 个 JSON。当前有效生产快照为 3,060 行，JSON deal 数与 DuckDB 当前有效 run 行数一致。两次固定输入下 5 个 JSON 的 SHA256 完全一致。JSON 可由 Python `json.loads` 解析，字段中没有 NaN 或 Infinity，缺失值保留为 null。

导出失败保护沿用 staging 写入方式，JSON 在全部 payload 构造与序列化成功后才开始替换目标文件。transform 在 DQ ERROR 时不会进入 CSV 或 JSON 导出阶段。

## 前端读取行为

- `web/src/services/warehouse.js` 使用相对 `BASE_URL` 的 `fetch` 读取五个 JSON，兼容 Vite 子路径部署。
- `web/src/main.jsx` 已移除模拟数据导入，首页、筛选、比较、详情和洞察组件从 JSON 记录读取数据。
- 缺失数值显示为破折号，不伪造历史最低价或评分。
- 当前只有一个历史快照，页面显示真实观测点，并说明趋势需要更多快照。
- 商店比较只聚合同一个 `game_id` 的真实报价。没有跨店报价时显示空状态。
- 图片仅使用仓库中存在的本地图片，缺图时隐藏图片元素。

## 测试状态

| 测试 | 结果 | 说明 |
|---|---|---|
| DuckDB JSON 导出 | PASS | 5 个文件实际生成 |
| 最新有效快照行数一致性 | PASS | JSON 3,060 行，对照 DWD 3,060 行 |
| JSON 解析与非有限数字 | PASS | `json.loads` 成功，`allow_nan=False` 序列化 |
| 固定输入重复导出确定性 | PASS | 5 个 JSON SHA256 相同 |
| Python 编译 | PASS | `src/export_web.py` 与 `src/transform.py` |
| `npm ci` | SKIP | 当前机器没有 node/npm，未能安装前端依赖 |
| `npm run build` | SKIP | 当前机器没有 node/npm，不能声称 Vite build 通过 |
| 浏览器交互与移动端 | SKIP | Vite server 与 Playwright 浏览器未运行 |
| 子路径部署 | SKIP | 代码使用 BASE_URL，但未通过构建产物和浏览器验证 |

## 未完成事项

- 当前环境缺少 Node.js 和 npm，不能验证 JSX/Vite 构建或运行浏览器 smoke test。
- 现有 `web/dist/` 是旧构建产物，本次未覆盖，也不代表已包含真实数据接入。
- CheapShark 实时比价仍未接入，当前展示的是最近一次通过 DQ 的静态 DuckDB 快照。
- 历史目前只有一个快照，价格图表没有可解释的时间趋势。

## 判定

**数据导出与静态前端接入代码：PASS。前端构建和浏览器验收：SKIP。** 在具备 Node/npm 的环境执行 `npm ci`、`npm run build` 和浏览器 smoke test 前，不将本次工作判为完整前端上线验收通过。
