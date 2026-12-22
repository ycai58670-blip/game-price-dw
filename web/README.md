# DealScope · 中文游戏比价前端

## 接入 game-price-dw 数仓数据

从仓库根目录运行 `python src/transform.py`。DQ 通过后会将五个 JSON 写到 `web/public/data/`。进入本目录后运行 `npm.cmd ci`，再用 `npm.cmd run dev` 或 `npm.cmd run build`。`scripts/prepare.mjs` 会读取 `public/data/` 并生成 Vite 使用的 `.feeds/feeds/` 分片，前端不会直接加载完整历史文件。

也可以通过 `DEALSCOPE_DATA` 指向其他 JSON 输入目录。正式模式缺少必需的 `deals.json` 或 `metadata.json` 时会停止 prepare，不会悄悄切换到演示数据。离线演示需显式运行 `npm.cmd run demo`。

React + Vite + ECharts。项目自带独立的示例页面与源码，保留原 game-price-dw/web 目录即可试用。无需登录。

## 先看演示

直接双击压缩包根目录的 DealScope_Final_preview.html。它内嵌本地图片和虚构报价、历史及评分，断网也能用，不会请求在线接口。试着搜索 Hades 或 哈迪斯，选择游戏，再切换历史商店。

需要修改源码时，在解压后的本目录打开 PowerShell，使用 Node.js 24 LTS 和 npm。

```powershell
npm.cmd ci
npm.cmd run demo
```

访问终端输出的地址。执行 npm.cmd run build:demo 可以重新生成离线 HTML 和 dist-demo。演示页禁用外部购买链接，未使用模拟上游史低。

## 读取现有数仓

把本目录放在 D:\面试\game-price-dw\DealScope_Final，与原来的 web 同级。无需移动或覆盖原始 JSON。首次运行过 npm.cmd ci 后，在本目录执行以下命令。

```powershell
$env:DEALSCOPE_DATA = (Resolve-Path '..\web\public\data').Path
npm.cmd run dev
```

另一种方法是把数仓导出的五个 JSON 复制到本项目 public/data/，使用默认位置时不设置 DEALSCOPE_DATA。切换回默认位置可执行 Remove-Item Env:DEALSCOPE_DATA -ErrorAction SilentlyContinue。

当 transform.py 重新生成 JSON 后，重启 npm.cmd run dev 或重新构建。正式版只读取真实数据输入，缺少必要数据会中止，不会自动用演示数据替代。

```powershell
npm.cmd test
npm.cmd run build
npm.cmd run preview
```

部署时仅发布成功构建的 dist/，不要上传演示版或原始 JSON。适用于 GitHub Pages 项目子路径，详情链接采用 #/game/游戏ID。仓库只需提交代码、说明和依赖锁，不需要提交 .feeds/、.demo/、dist/、dist-demo/、node_modules 或每日 JSON。此包未改动 SQL 和已有生产工作流。

## 数据约定和复核

请先对照实际导出字段。此包依据此前提供的字段说明制作，未读取你电脑上的正式 JSON。

- deals.json 和 metadata.json 为必需。报价支持数组，或 deals、rows、records、data、quotes 下的数组。使用同一有效批次、同一币种的一行一报价数据。game_id、store_id 为数字 ID，游戏名 game_title，售价 sale_price_usd，原价 retail_price_usd，折扣 discount_pct 用 0 到 100 百分数。deal_id 用于跳转，有效报价 ID 不允许重复。可选 deal_value_index、bayesian_rating、title_zh、thumb_url、steam_app_id，缺失指标不入对应排行榜。支持的别名见 src/model.js。游戏名称若没有可靠中文译名将使用上游原名。仅按游戏 ID 分组，不自动合并版本。
- metadata.json 建议有 snapshot_date 或 snapshot_at，未提供则显示日期缺失。上游对有效运行及 DQ 的校验由现有数仓执行。
- stores.json 可为数组或 stores、rows、records、data 下的数组，含 store_id 和 store_name。未匹配的店铺只展示 ID。
- history.json 可使用平铺数组，或 rows、records、data、prices、history 下的数组，也支持以游戏 ID 为键的数组对象。每条需要明确的 game_id（或其分组键）、store_id、snapshot_date 和 sale_price_usd。不把缺失价格当作零，不猜测促销结束。海外时间戳请在上游按统一时间口径处理。只有一个观测点时只显示记录。超过 36 小时的间隔断开。没有历史文件也可使用当前报价。
- market.json 可包含 daily、trends 或 daily_trend 数组，每天一条，字段 snapshot_date、quote_count。没有可用的多日聚合时隐藏趋势图。商店数量分布、价格及折扣区间由脚本对最新输入快照计数，独立游戏以 game_id 去重，折扣缺失不进折扣分布。已由 ADS 算出的评分和价值指数直接透传。
- 检查构建日志中的报价、游戏、商店数以及历史观测数。以你当天实际导出为准。先抽查低价、高分、无评分、跨店、单点和无历史样本，再接入部署。
- 如果原有 warehouse.js 有更具体的字段或单位转换，请把相同映射迁到 src/model.js；出现错误时检查 scripts/prepare.mjs，不要为通过验收填假值。

## 页面如何获取数据

构建脚本在本地或 CI 把原始文件预处理到 .feeds/feeds/，Vite 发布为 dist/feeds/。首页首屏只有一份 home.json，内含 4 款精选及最多 10 条综合榜单记录。每个榜单从符合条件的报价里按对应指标排序，游戏去重后保留最多 100 款，每页 10 条。价格榜优先最低现价。缺失综合评分时可回退至低价推荐。

搜索框聚焦后才读取搜索索引，提交后再请求 CheapShark，合并同 ID 结果。指定游戏通过数字 game_id 对 256 取余读取报价和历史分片，只取该游戏。采用固定分片，数据继续增长时再评估按年份或月份细分。构建机目前仍需读取完整历史输入，分片优化的是浏览器侧流量。

实时查询的每个 URL 使用 60 秒内存缓存和 12 秒超时。实时结果与快照分开展示，实时失败时回退到有日期标识的本地快照。上游记录史低来自详情返回的 cheapestPriceEver；本地观测最低价仅覆盖自有样本。价差按同一游戏 ID 的展示报价计算，购买前应核对激活地区和具体版本。商店跳转使用 CheapShark redirect。接口说明 https://apidocs.cheapshark.com/ 。游戏图片沿用旧原型中的 Steam 商店封面，权利属于相应权利人。

## 测试

- npm.cmd test 验证零价、空评分、字段匹配、搜索、去重、报价 ID 编码和分片。
- tests/smoke.py 用 Python Playwright 测试离线预览。需要安装 playwright 与其 chromium 浏览器，在本目录执行 python tests/smoke.py。可通过 CHROMIUM_PATH 指定浏览器位置。
- 本次使用合成的 3,060 条报价验证了正式构建路径、翻页、单点观测与接口失败回退。合成输入未打入正式包。请在你的网络和实际生产数据上复核在线报价、时效与字段映射。
