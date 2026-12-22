# Game Price DW 上线前验收报告

## 验收结论

**当前不满足生产上线条件。** 隔离环境中的 SQL 全链路、状态映射、重复 transform、DQ 导出保护和模拟三步流程已通过。CheapShark 真实接口未提供可确认结束状态的字段，也未能取得真实退榜报价，因此 `NO_ACTIVE_DEAL` / `ENDED` 尚不能由接口证据支持。当前仓库正式 ODS 仍只有旧 `dt=` 分区，没有新的 manifest 或 `run_id` 分区，生产数据全链路未能用新契约执行。

## 实际执行命令

| 命令 | 结果 | 说明 |
|---|---|---|
| `python -m py_compile src/extract.py src/verify_missing_deals.py src/transform.py` | PASS | Python 语法检查 |
| `python tests/run_acceptance.py`（设置 `PYTHONPATH=.acceptance_runtime`） | PASS | 见下方隔离验收结果 |
| Python requests + CheapShark `/deals`、`/games` 请求脚本 | PASS | 真实 API 请求，响应保存在 fixtures |
| 直接对正式 `data/ods` 执行 transform | SKIP | 正式 ODS 仍是旧 `dt=` 格式，缺少 `run_manifests` 与 `run_id` 数据。为避免触碰正式 CSV 和 DuckDB，没有在正式目录执行重建 |
| GitHub Actions 远程 workflow | SKIP | 本地不能证明 GitHub runner、仓库权限和 push 行为 |

## 接口语义实测

原始响应和采集时间保存在 [historical_responses.json](../tests/fixtures/api_semantics/historical_responses.json)。另一次小规模当前主榜样本保存在 [cheapshark_responses.json](../tests/fixtures/api_semantics/cheapshark_responses.json)。请求使用本地旧 ODS 中 3 个真实游戏 ID 与报价 ID。

| 请求 | 预期 | 实际 | 状态 |
|---|---|---|---|
| 单报价 `/deals?id={dealID}`，3 个真实报价 | 200 并返回当前报价信息 | 3 次均 200，`gameInfo` 含 `storeID`、`gameID`、`salePrice`、`retailPrice`，无 `isOnSale` | PASS |
| 单游戏 `/games?id={gameID}`，3 个真实游戏 | 200 并返回游戏及报价列表 | 3 次均 200，返回 `info`、`cheapestPriceEver`、`deals` | PASS |
| 批量游戏 `/games?ids=...` | 返回以 game ID 为键的对象 | 200，返回 3 个 game ID 键 | PASS |
| 真实退榜报价的详情响应 | 观察退榜后报价是否仍存在及结束语义 | 正式 ODS 只有单日旧快照，未包含可证明退榜的历史对象 | SKIP |
| 用详情字段判断促销结束 | 应有明确且可重复验证的结束证据 | `gameInfo` 没有 `isOnSale`。`salePrice < retailPrice` 能支持 ACTIVE，价格相等不能证明促销结束 | SKIP |

接口原始观察表明单报价详情是以 `dealID` 查询，字段包含商店和当前价格。当前状态映射因此只把折扣价映射为 `ACTIVE`。原价状态、空报价、404 和失败请求不会映射为 `NO_ACTIVE_DEAL`，请求失败保留 `REQUEST_FAILED`，无法解析保留 `INVALID_RESPONSE`，其他情况保留 `UNRESOLVED`。

## 隔离 SQL 与状态测试

测试 Parquet 位于 `tests/fixtures/pipeline/ods`，由验收脚本生成，与正式 `data/ods` 分开。测试包含 4 个 manifest 批次，其中 1 个批次标为 INVALID；还包含主榜活动、退榜仍促销、明确无活跃报价、核验耗尽、重复运行、空核验历史及重新出现对象。

| 场景 | 预期 | 实际 | 状态 |
|---|---|---|---|
| 正常在榜 | `ACTIVE` | `game-20 = ACTIVE` | PASS |
| 退榜且核验为折扣价 | `ACTIVE_OFF_CHART` | `game-17 = ACTIVE_OFF_CHART` | PASS |
| 明确无活跃报价的 fixture | `NO_ACTIVE_DEAL` 且有确认时间 | `game-18 = NO_ACTIVE_DEAL` | PASS |
| 三次核验仍不可判定 | `UNRESOLVED` | `game-19 = UNRESOLVED` | PASS |
| 无效采集批次 | 不触发生命周期流失 | invalid manifest 被排除，DQ WARN 计数 1 | PASS |
| 重新上榜对象 | 当前状态为 `ACTIVE` | `game-20 = ACTIVE`，不进入待核验候选 | PASS |
| 历史未关闭事件与预算筛选 | 已完成核验或达到 3 次的事件不再请求 | 候选只剩未完成预算的 `game-16` | PASS |
| 空核验目录 | 查询成功并按事件生成候选 | 4 个 fixture 退榜对象进入候选 | PASS |
| 同日重复 transform | CSV 内容稳定 | 两次导出 SHA256 完全一致 | PASS |
| DQ ERROR | 正式导出不被覆盖 | 注入 ERROR 后命令失败，sentinel CSV 内容保留 | PASS |
| 5 层 SQL 执行 | 所有 DIM、DWD、ADS SQL 可执行 | 2 DIM、3 DWD、10 ADS SQL 全部执行 | PASS |
| DQ 和 exports | 规则返回统一列且所有 exports 生成 | 11 条 DQ 返回，10 个 CSV 生成 | PASS |
| 多次真实退榜重新入榜再退榜 episode | 事件 ID 能按有效 run 确定 | fixture 覆盖重返当前榜单，但未覆盖后续第二次真实退榜 | SKIP |

隔离运行日志显示所有 ERROR 规则 `failed_rows = 0`。无效 manifest 产生 1 条 WARN，未阻断 CSV 导出。

## 代码与模型审计结果

| 审计项 | 结果 | 证据或限制 |
|---|---|---|
| manifest 分页完整性 | PASS（模拟数据） | 校验总页数响应头、成功状态、页数、非空记录、商店请求和未知商店数 |
| 商店覆盖异常保护 | PASS（静态和 fixture） | 发现主榜 storeID 不在 stores 响应时 manifest 标为 INVALID，生命周期排除 |
| 核验事件 ID | PASS（模拟数据） | 使用报价对象和相邻有效 run 构建 `missing_event_id`，预算按 event ID 汇总 |
| 历史未关闭事件 | PASS（模拟数据） | 待核验从所有有效 run 计算并排除之后重新出现的对象 |
| 核验与主榜物理隔离 | PASS | 主榜和核验分别写入 `ods/deals` 与 `ods/verifications`，DWD 单独建表 |
| 旧 `dt=` 历史分区 | PASS（保护行为） | 未由 `verify_missing_deals.py` 当作有效 run；没有 manifest 时不生成退榜候选 |
| 同日重复 extract | PASS（模拟 API） | UUID run_id 产生独立目录，无覆盖 |
| transform 导出保护 | PASS | staging 导出在 DQ 通过后才移动到正式导出目录 |
| 跨日真实调度 | SKIP | 当前没有多日真实 `run_id` 样本，GitHub runner 未执行 |
| 空核验 Parquet 类型兼容性 | PASS（模拟数据） | 空目录和空事实 schema 执行候选查询成功 |

## 发现并修复的问题

1. CheapShark ODS 的 `dealID` 是 URL 编码值。直接传给 `requests` 会再次编码并导致详情请求 404。核验前现调用 `unquote`。实测响应保留原编码 ID，查询传解码值成功。
2. manifest 之前只检查页数计数，缺少响应头存在性、空结果和商店覆盖验证。现新增这些字段并将不完整批次标 INVALID，生命周期和候选查询只读取有效批次。
3. 核验候选之前只比较最近两个 run。现按所有有效 run 识别尚未结束且之后未重新出现的事件，并按 `missing_event_id` 汇总历史核验次数。
4. 缺少核验 Parquet 时空查询字段不全。补上 `promotion_status` 空列，并通过空目录场景。
5. 多张 CSV 存在并列排序无次级键，重复执行时行顺序变化。导出增加稳定排序键，指数排名增加确定性 tie breaker。
6. 抽取失败时原先可能把已有部分数据先标为有效。现在 deal Parquet 写完后才写 VALID manifest，API 分页失败只写 INVALID manifest。

## 修改文件

- Python：`src/extract.py`、`src/verify_missing_deals.py`、`src/transform.py`
- SQL：`sql/01_dim`、`sql/02_dwd`、`sql/03_ads`、`sql/04_dq`、`sql/05_exports`
- 工作流：`.github/workflows/daily_pipeline.yml`
- 验收资产：`tests/run_acceptance.py`、`tests/fixtures/api_semantics/*.json`、`tests/fixtures/pipeline/ods/**`

## 尚存风险与上线前待办

- CheapShark 详情接口未返回 `isOnSale`，原价响应不能作为结束证据。需要实测真实退榜报价或取得明确 API 语义后，才能启用 `NO_ACTIVE_DEAL`。
- 生产 ODS 仍为旧 `dt=` 分区，尚未有真实 run manifest。新状态机目前只能在新的有效 run 积累后开始判断。
- 目前隔离 fixtures 覆盖重新上榜，但没有覆盖同一报价对象第二次退榜的多 episode 状态呈现。
- GitHub Actions 远程 runner、仓库 push 权限和真实三步网络流程未运行。
- 本机隔离依赖安装目录 `.acceptance_runtime` 仅用于此次测试，不属于项目运行依赖。

## 最终判定

**不通过生产上线验收，允许进入隔离试运行。** 隔离 SQL 与工作流逻辑测试通过，真实接口基础字段已验证；促销结束状态证据、生产格式历史数据沉淀及远程 workflow 仍未完成验证。

## 本地生产试运行补充记录（2026-12-21）

本节更新并取代上面的旧生产试运行结论。旧版 `dt=` 分区在运行前备份后移入 `data/legacy_ods/`，仍保留原始 Parquet 供历史业务分析；新版 SQL glob 只读取 `data/ods` 下的 `snapshot_date/run_id` 分区。

### 备份与实际流程

运行前备份目录为 `data/backups/pre_local_production_20261221_203750/`，其中包括原 DuckDB、6 个旧 CSV 和全部旧 ODS Parquet。

按顺序实际执行了以下命令：

```text
python src/extract.py
python src/verify_missing_deals.py
python src/transform.py
```

三步均退出成功。采集 API 有 51 页，记录 3,060 条 deal。最终 manifest `run_id=35d434f713824d6ea29b956e0e6d8ca7` 状态为 `VALID`，页数为 51/51，响应总页数为 50，商店 API 返回 35 家，主榜覆盖 13 家，未知商店数为 0。实际文件路径如下：

```text
data/ods/deals/snapshot_date=2026-12-21/run_id=35d434f713824d6ea29b956e0e6d8ca7/deals.parquet
data/ods/run_manifests/snapshot_date=2026-12-21/run_id=35d434f713824d6ea29b956e0e6d8ca7/run_manifests.parquet
data/ods/stores/snapshot_date=2026-12-21/run_id=35d434f713824d6ea29b956e0e6d8ca7/stores.parquet
data/ods/fx_rates/snapshot_date=2026-12-21/run_id=35d434f713824d6ea29b956e0e6d8ca7/fx_rates.parquet
data/ods/verifications/snapshot_date=2026-12-21/run_id=692aed3104094b84a787dc9ff6d19f1c/verifications.parquet
```

这是第一条新版有效 run，没有前一条有效新版快照，因此首次定向核验候选为 0，仍生成空核验 Parquet。主榜有 3,060 行和 3,060 个 `(store_id, game_id)` 对象，生命周期全部为 `ACTIVE`。DWD、ADS 表已实际建成，10 个导出 CSV 已写入 `data/ads_export/`。

### 指标口径修正及实测值

- `verification_valid_response_rate_pct` 为 `request_status = SUCCESS` 的 API 请求数除以全部 API 请求数，按请求行计数。
- `missing_event_verification_coverage_pct` 为至少有一次核验的去重 `missing_event_id` 除以全部去重退榜事件数。
- `verified_still_on_sale_share_pct` 为有效样本中 `ACTIVE_OFF_CHART` 去重事件数除以可判定的去重事件数。可判定状态集合保留 `ACTIVE_OFF_CHART`、`NO_ACTIVE_DEAL`、预留 `ENDED`。
- `all_missing_events_still_on_sale_lower_bound_pct` 为所有退榜事件中已确认仍促销的去重事件数除以全部去重退榜事件数。
- 所有指标在分母为 0 时使用 `NULLIF` 返回 NULL。下界指标在有退榜事件但无核验确认时返回 0。
- `ENDED` 保留为预留值。当前详情响应没有 `isOnSale`，相同原价、报价缺失及请求失败均不会推断结束。

本次真实快照只有一个有效 run、0 个 missing event、0 个核验请求，所以留存/流失、API 有效响应率、事件核验覆盖率和有效样本仍促销比例均为 NULL。全事件仍促销确认下界也是 NULL，因为退榜事件分母为 0。

### 本轮回归测试

| 测试 | 预期 | 实际 | 状态 |
|---|---|---|---|
| `python tests/run_acceptance.py` | 隔离全链路及状态用例通过 | 退出码 0，10 个 CSV 全部生成 | PASS |
| 有效 API 响应率粒度 | 5 个 API 请求中 2 个 SUCCESS 为 40% | 40.00% | PASS |
| 事件核验覆盖率 | 4 个 missing event 中 3 个被核验为 75% | 75.00% | PASS |
| 有效样本仍促销比例 | 2 个可判定事件中 1 个仍促销为 50% | 50.00% | PASS |
| 全事件仍促销下界 | 4 个事件中 1 个确认仍促销为 25% | 25.00% | PASS |
| 零分母 | 无请求/可判定样本返回 NULL | 请求响应率、有效样本比例均为 NULL；零退榜事件下界为 NULL | PASS |
| 原价详情响应 | 不判结束 | `UNRESOLVED` | PASS |
| 无 `isOnSale` 字段的折扣详情 | 判为 ACTIVE | `ACTIVE` | PASS |
| 有效 `isOnSale=0` 的合成响应 | 判为 NO_ACTIVE_DEAL | `NO_ACTIVE_DEAL` | PASS |
| 固定生产输入重复 transform | 数据指标与 CSV 字节稳定 | SQL 精度归一后，10 个 CSV SHA256 和分析指标相同 | PASS |
| 生产 DQ 门禁 | ERROR 为 0 方可导出 | 全部 ERROR `failed_rows=0`，manifest WARN=0 | PASS |
| 生产价格逻辑 WARN | 价格逻辑异常数 | 0 | PASS |
| 未来发售日期 WARN | 仅告警不阻断 | 6 行 WARN | PASS |
| GitHub Actions 远程运行 | 不触发远程任务 | 未运行 | SKIP |

固定输入重复运行中首次发现 Z-score 与 Spearman 有约 `1e-16` 的浮点差异。现将 Z-score 舍入到 8 位，并将 Spearman 相关系数舍入到 8 位。缺少最终排序键的 CSV 增加稳定次级排序键。修复后重复运行的 10 个导出哈希与核心分析指标一致。

### 本地与远程判定

**本地生产试运行：PASS。** 新版 ODS 首次真实采集、manifest 校验、空核验、五层 SQL、DQ 门禁、正式 CSV 导出和固定输入确定性回归均有实际执行证据。

**远程 GitHub Actions 上线条件：尚未验证。** 本轮没有触发远程 workflow。当前仅有一条有效生产快照，跨日事件追踪尚无真实样本；CheapShark 结束语义仍未证实。按用户要求，本次不启动远程任务。
