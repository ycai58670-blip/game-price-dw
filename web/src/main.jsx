import React, { useEffect, useMemo, useState, useRef } from 'react'
import { createRoot } from 'react-dom/client'
import {
  Gamepad2,
  Search,
  ChevronRight,
  ArrowUpRight,
  ArrowLeft,
  ChevronLeft,
  TicketPercent,
  ChartNoAxesCombined,
  Layers,
  Star,
  Flame,
  Clock3,
  ArrowRight,
} from 'lucide-react'
import { feed, lookup, liveGame } from './api'
import { money, num, shard, redirect, localMatches, keys, ratingSourceUrl } from './model'
import Trend from './Trend'
import './style.css'

function useLoad(load, dep) {
  const [state, set] = useState({})
  useEffect(() => {
    let active = true
    load().then(
      (value) => {
        if (active) set({ dep, value })
      },
      () => {
        if (active) set({ dep, failed: true })
      },
    )
    return () => {
      active = false
    }
  }, [dep])
  return state.dep === dep ? state : {}
}
function go(path) {
  location.hash = path
}
function Art({ d, fallback = null }) {
  const [broken, set] = useState(null)
  const primary = window.__OFFLINE__?.images?.[d.image] || d.image
  const src = !primary || broken === primary ? fallback : primary
  return (
    <div className="art">
      {src && broken !== src ? (
        <img loading="lazy" src={src} alt={d.name} onError={() => set(src)} />
      ) : (
        <Gamepad2 size={38} />
      )}
    </div>
  )
}
function Off({ v }) {
  return v > 0 ? <span className="off">{'\u2212'}{v >= 99.5 && v < 100 ? v.toFixed(1) : Math.round(v)}%</span> : null
}
function Badges({ d }) {
  const free = d.price === 0 && d.original > 0 && d.isOnSale
  return <span className="game-badges">{free && <em className="free-badge">{'\u9650\u65f6\u514d\u8d39'}</em>}{d.recentLow && <em className="recent-low-badge">{'\u8fd1\u671f\u4f4e\u4ef7'}</em>}</span>
}
function Time({ meta }) {
  const label = meta.demo ? '\u6a21\u62df\u6570\u636e \u00b7 \u66f4\u65b0\u4e8e' : '\u66f4\u65b0\u4e8e'
  return <span className="time"><Clock3 size={14}/>{label} {String(meta.date).slice(0, 10)}</span>
}
function Box({ children }) {
  return <div className="empty">{children}</div>
}
function SearchBox({ term = '', auto = false, placeholder = '\u641c\u7d22\u6e38\u620f\u540d\u79f0\uff0c\u67e5\u770b\u5404\u5546\u5e97\u4ef7\u683c' }) {
  const [query, setQuery] = useState(term)
  const [open, setOpen] = useState(false)
  const [list, setList] = useState([])
  function focus() {
    setOpen(true)
    feed('search').then(setList).catch(() => {})
  }
  const matches = query.trim() && open ? localMatches(list, query).slice(0, 5) : []
  return <div className="searchBox" onBlur={(event) => { if (!event.currentTarget.contains(event.relatedTarget)) setOpen(false) }}>
    <form onSubmit={(event) => { event.preventDefault(); if (!query.trim()) return; setOpen(false); go('/search/' + encodeURIComponent(query.trim())) }}>
      <Search size={22}/><input type="search" autoFocus={auto} placeholder={placeholder} aria-label={'\u641c\u7d22\u6e38\u620f\u540d\u79f0'} value={query} onFocus={focus} onChange={(event) => { setQuery(event.target.value); setOpen(true) }} onKeyDown={(event) => { if (event.key === 'Escape') setOpen(false) }}/>
      <button className="primary" disabled={!query.trim()}>{'\u67e5\u770b\u5546\u5e97\u62a5\u4ef7'} <ArrowRight size={17}/></button>
    </form>
    {!!matches.length && <div className="suggest">{matches.map((item) => <a href={'#/game/' + item.id} key={item.id}><span>{item.name}</span><small>{money(item.price)} {'\u8d77'}</small></a>)}</div>}
  </div>
}
function PageNav({ page, set, n }) {
  const total = Math.ceil(n / 10)
  if (total < 2) return null
  return <div className="pages">
    <button disabled={page === 0} onClick={() => set(page - 1)}><ChevronLeft size={16}/>{'\u4e0a\u4e00\u9875'}</button>
    <span>{'\u7b2c'} {page + 1} / {total} {'\u9875'}</span>
    <button disabled={page + 1 >= total} onClick={() => set(page + 1)}>{'\u4e0b\u4e00\u9875'}<ChevronRight size={16}/></button>
  </div>
}
const names = {
  score: '\u7efc\u5408\u63a8\u8350',
  free: '\u9650\u65f6\u514d\u8d39',
  cheap: '\u4f4e\u4ef7\u597d\u7269',
  discount: '\u8d85\u503c\u6298\u6263',
}
function Ranking({ home }) {
  const [key, choose] = useState(home.total ? 'score' : 'cheap')
  const [page, flip] = useState(0)
  const [cheapLimit, setCheapLimit] = useState(5)
  const ref = useRef(null)
  const first = key === 'score' && page === 0
  const { value, failed } = useLoad(
    () => (first ? Promise.resolve(home.first) : feed('ranking/' + key)),
    key + first,
  )
  const candidates = key === 'cheap' ? value?.filter((deal) => deal.price <= cheapLimit) : value
  const list = candidates?.slice(page * 10, Math.min(page * 10 + 10, 100)) ?? []
  const fields = {
    score: ['\u6298\u6263', '\u53c2\u8003\u552e\u4ef7', '\u63a8\u8350\u6307\u6570'],
    free: ['\u539f\u4ef7', '\u514d\u8d39\u9886\u53d6', '\u524d\u5f80\u5546\u5e97'],
    cheap: ['\u6298\u6263', '\u53c2\u8003\u552e\u4ef7', 'Steam \u597d\u8bc4\u7387'],
    discount: ['\u6298\u6263', '\u53c2\u8003\u552e\u4ef7', '\u8282\u7701\u91d1\u989d'],
  }[key]
  const total = first ? home.total : Math.min(candidates?.length || 0, 100)
  function columnValues(deal) {
    if (key === 'free') {
      return [
        <b key="original">{money(deal.original)}</b>,
        <span key="free" className="free-action">{'\u514d\u8d39\u9886\u53d6'}</span>,
        <button key="store" className="store-link" onClick={(event) => { event.stopPropagation(); if (deal.deal && !home.meta.demo) window.open(redirect(deal.deal), '_blank', 'noopener,noreferrer') }}>{'\u524d\u5f80\u5546\u5e97'}</button>,
      ]
    }
    if (key === 'cheap') {
      const ratingText = deal.playerRating == null ? '\u2014' : `${deal.playerRating.toFixed(0)}%`
      const countText = deal.ratingCount == null ? '' : ` \u00b7 ${deal.ratingCount.toLocaleString()}`
      return [
        <span key="discount"><Off v={deal.discount}/></span>,
        <b key="price">{money(deal.price)}</b>,
        <span key="rating" className="score" title={`Steam \u597d\u8bc4\u7387${countText ? ' \u00b7 \u8bc4\u4ef7\u6570 ' + deal.ratingCount.toLocaleString() : ''}`}>{ratingText}{countText}</span>,
      ]
    }
    const metric = key === 'score' ? deal.score : key === 'discount' ? deal.saving : deal.discount
    const valueText = metric == null ? '\u2014' : key === 'score' ? metric.toFixed(1) : money(metric)
    return [
      <span key="discount"><Off v={deal.discount}/></span>,
      <b key="price">{money(deal.price)}</b>,
      <span key="metric" className="score">{valueText}</span>,
    ]
  }
  return (
    <section ref={ref} className="ranking">
      <div className="bar">
        <h2><Layers />{names[key]}</h2>
        <div className="tabs">
          {keys.map((k) => (
            <button key={k} className={key === k ? 'chosen' : ''} onClick={() => { flip(0); choose(k) }}>
              {names[k]}
            </button>
          ))}
        </div>
      </div>
      {key === 'cheap' && <div className="price-filters" aria-label={'\u4ef7\u683c\u8303\u56f4'}>{[1, 3, 5].map((limit) => <button key={limit} className={cheapLimit === limit ? 'chosen' : ''} onClick={() => { setCheapLimit(limit); flip(0) }}>{`$${limit} \u4ee5\u5185`}</button>)}</div>}
      <div className="board">
        <div className="line headings">
          <span>{'\u6392\u540d'}</span><span>{'\u6e38\u620f'}</span><span>{'\u5546\u5e97'}</span>
          <span>{fields[0]}</span><span>{fields[1]}</span>
          <span>{fields[2]}</span><i />
        </div>
        {list.map((d, i) => (
          <div className="line" role="link" tabIndex={0} onClick={() => go('/game/' + d.id)} onKeyDown={(event) => { if (event.target === event.currentTarget && (event.key === 'Enter' || event.key === ' ')) { event.preventDefault(); go('/game/' + d.id) } }} key={d.id}>
            <span className="rank">{String(page * 10 + i + 1).padStart(2, '0')}</span>
            <div className="titleCell"><Art d={d}/><strong>{d.name}<small>{d.name !== d.english ? d.english : ''}</small><Badges d={d}/></strong></div>
            <span className="store">{d.store}</span>
            {columnValues(d)}
            <ChevronRight size={16}/>
          </div>
        ))}
        {!list.length && <Box>{failed ? '\u6682\u65f6\u65e0\u6cd5\u52a0\u8f7d\u699c\u5355\uff0c\u8bf7\u7a0d\u540e\u91cd\u8bd5' : value ? '\u8fd9\u4e2a\u699c\u5355\u6682\u65f6\u6ca1\u6709\u7b26\u5408\u7684\u62a5\u4ef7' : '\u6b63\u5728\u52a0\u8f7d\u699c\u5355\u2026'}</Box>}
      </div>
      <PageNav n={total} page={page} set={(p) => { flip(p); ref.current?.scrollIntoView() }}/>
    </section>
  )
}
function Home({ home }) {
  const featured = home.featured || home.top.map((deal, index) => ({
    ...deal,
    featureLabel: ['\u7efc\u5408\u7cbe\u9009', '\u9650\u65f6\u514d\u8d39', '\u4f4e\u4ef7\u4f73\u4f5c', '\u8de8\u5e97\u4f18\u9009'][index],
  }))
  return <>
    <section className="hero">
      <h1>{'\u60f3\u73a9\u7684\u6e38\u620f\uff0c'}<span>{'\u54ea\u91cc\u4e70\u66f4\u5212\u7b97\uff1f'}</span></h1>
      <SearchBox placeholder={'\u641c\u7d22\u6e38\u620f\u540d\u79f0\uff0c\u67e5\u770b\u5404\u5546\u5e97\u4ef7\u683c'} />
      <div className="quick"><small>{'\u5feb\u901f\u67e5\u4ef7'}</small>{home.top.slice(0, 3).map((d) => <a key={d.id} href={'#/game/' + d.id}>{d.name}</a>)}</div>
    </section>
    <div className="bar"><h2><Flame />{'\u7cbe\u9009\u63a8\u8350'}</h2><Time meta={home.meta}/></div>
    <div className="cards">{featured.slice(0, 4).map((d) => (
      <a className="card" key={d.id} href={'#/game/' + d.id}>
        <Art d={d}/><Off v={d.discount}/>
        <div className="cardbody"><div className="feature-label">{d.featureLabel}</div><strong title={d.name}>{d.name}</strong>
          {d.name !== d.english && <small className="english-title">{d.english}</small>}
          <div className="sub"><span>{d.store}</span>{d.playerRating != null && <span className="score"><Star size={13}/>{'\u597d\u8bc4 '}{d.playerRating.toFixed(0)}%</span>}</div>
          <div className="cash"><b>{money(d.price)}</b>{d.original != null && d.original > d.price && <del>{money(d.original)}</del>}<ArrowUpRight size={19}/></div>
          {d.featureLabel === '\u7efc\u5408\u7cbe\u9009' && d.score != null && <small className="feature-detail">{'\u63a8\u8350\u6307\u6570'} {d.score.toFixed(1)}</small>}
          {d.featureLabel === '\u8de8\u5e97\u4f18\u9009' && d.crossStoreSaving > 0 && <small className="feature-detail">{'\u5f53\u524d\u6700\u4f4e\u4ef7 \u00b7 \u8f83\u6b21\u4f4e\u4ef7\u8282\u7701'} {money(d.crossStoreSaving)}</small>}
          <Badges d={d}/>
        </div>
      </a>
    ))}</div>
    <Ranking home={home}/>
  </>
}
function Results({ home, term }) {
  const [page, setPage] = useState(0)
  const comparison = useLoad(() => feed('comparison'), 'comparison')
  const local = useLoad(() => feed('search').then((rows) => localMatches(rows, term)), term)
  const remote = useLoad(() => home.meta.demo || !term ? Promise.resolve([]) : lookup(term), term)
  const all = new Map()
  for (const item of [...(local.value || []), ...(remote.value || [])]) if (!all.has(item.id)) all.set(item.id, item)
  const rows = [...all.values()]
  return <section className="results">
    <h1>{'\u6e38\u620f\u6bd4\u4ef7'}</h1><SearchBox term={term} auto={!term}/>
    {!term ? <>
      <div className="bar"><h2>{'\u8de8\u5e97\u6bd4\u4ef7\u63a8\u8350'}</h2><small>{comparison.value ? `${comparison.value.length} \u6b3e\u53ef\u6bd4\u6e38\u620f` : ''}</small></div>
      <p className="compare-note">{'\u6309\u8f83\u6b21\u4f4e\u4ef7\u8282\u7701\u91d1\u989d\u6392\u5e8f\uff0c\u4ec5\u6bd4\u8f83\u672c\u6b21\u5df2\u91c7\u96c6\u5230\u62a5\u4ef7\u7684\u5546\u5e97\u3002'}</p>
      {comparison.value?.length
        ? <ComparisonTable rows={comparison.value.slice(page * 10, page * 10 + 10)}/>
        : comparison.value
          ? <Box>{'\u5f53\u524d\u6ca1\u6709\u81f3\u5c11\u4e24\u5bb6\u5546\u5e97\u53ef\u6bd4\u7684\u6e38\u620f\u3002'}</Box>
          : <Box>{comparison.failed ? '\u6682\u65f6\u65e0\u6cd5\u52a0\u8f7d\u8de8\u5e97\u6bd4\u4ef7\uff0c\u8bf7\u7a0d\u540e\u91cd\u8bd5\u3002' : '\u6b63\u5728\u8ba1\u7b97\u8de8\u5e97\u62a5\u4ef7\u2026'}</Box>}
      <PageNav page={page} set={setPage} n={comparison.value?.length || 0}/>
    </> : <>
      <div className="bar"><h2>{'\u201c'}{term}{'\u201d'} {'\u7684\u641c\u7d22\u7ed3\u679c'}</h2><small>{rows.length} {'\u6b3e'}</small></div>
      {remote.failed && <p className="hint">{'\u5728\u7ebf\u67e5\u8be2\u6682\u65f6\u4e0d\u53ef\u7528\uff0c\u4ecd\u53ef\u67e5\u770b\u5df2\u6709\u62a5\u4ef7\u3002'}</p>}
      {!remote.value && !remote.failed && <p>{'\u6b63\u5728\u67e5\u8be2\u5176\u4ed6\u5546\u5e97\u2026'}</p>}
      {local.failed && <p>{'\u641c\u7d22\u6570\u636e\u6682\u65f6\u65e0\u6cd5\u52a0\u8f7d\u3002'}</p>}
      <Choices rows={rows.slice(page * 10, page * 10 + 10)}/>
      {!rows.length && local.value && (remote.value || remote.failed) && <Box>{'\u6ca1\u627e\u5230\u5339\u914d\u6e38\u620f\uff0c\u8bf7\u6362\u4e2a\u540d\u79f0\u8bd5\u8bd5\u3002'}</Box>}
      <PageNav page={page} set={setPage} n={rows.length}/>
    </>}
  </section>
}
function ComparisonTable({ rows }) {
  return <div className="compare-scroll"><div className="compare-table">
    <div className="compare-row compare-headings"><span>{'\u6e38\u620f'}</span><span>{'\u53ef\u6bd4\u5546\u5e97\u6570'}</span><span>{'\u6700\u4f4e\u62a5\u4ef7\u5546\u5e97'}</span><span>{'\u6700\u4f4e\u552e\u4ef7'}</span><span>{'\u8f83\u6b21\u4f4e\u4ef7\u8282\u7701'}</span><span>{'\u64cd\u4f5c'}</span></div>
    {rows.map((deal) => <a className="compare-row" href={'#/game/' + deal.id} key={deal.id}>
      <span className="compare-game"><Art d={deal}/><strong>{deal.name}<small>{deal.name !== deal.english ? deal.english : ''}</small></strong></span>
      <span>{deal.storeCount}</span>
      <span>{deal.store}</span>
      <b>{money(deal.price)}</b>
      <b className="compare-saving">{money(deal.crossStoreSaving)}</b>
      <span className="compare-action">{'\u67e5\u770b\u6bd4\u4ef7'} <ChevronRight size={15}/></span>
    </a>)}
  </div></div>
}
function Choices({ rows }) {
  return <div className="board">{rows.map((item) => <a key={item.id} className="choice" href={'#/game/' + item.id}><Art d={item}/><strong>{item.name}<small>{item.english !== item.name ? item.english : ''}</small></strong><span>{item.price != null ? `${'\u53c2\u8003\u4ef7'} ${money(item.price)} ${'\u8d77'}` : '\u67e5\u770b\u5546\u5e97\u62a5\u4ef7'}</span><ChevronRight size={18}/></a>)}</div>
}
function History({ points, offers, names }) {
  const shops = new Map()
  for (const item of [...offers, ...points]) shops.set(item.sid, item.store || names[item.sid] || item.sid)
  const [sid, set] = useState('')
  const active = sid || points.find((point) => point.sid === offers[0]?.sid)?.sid || points[0]?.sid || offers[0]?.sid || ''
  const data = useMemo(() => points.filter((point) => point.sid === active).sort((a, b) => a.date.localeCompare(b.date)), [points, active])
  const observedLow = data.reduce((value, point) => Math.min(value, point.price), Infinity)
  return <section className="panel historical">
    <div className="bar"><h2><ChartNoAxesCombined />{'\u5386\u53f2\u4ef7\u683c\u8d70\u52bf'}</h2>
      {shops.size > 0 && <select aria-label={'\u5546\u5e97\u5386\u53f2\u89c2\u6d4b'} value={active} onChange={(event) => set(event.target.value)}>{[...shops].map(([id, name]) => <option key={id} value={id}>{name}</option>)}</select>}
    </div>
    {data.length > 1 ? <>
      <div className="sub">{'\u672c\u7ad9\u8bb0\u5f55\u6700\u4f4e\u4ef7'} <b>{money(observedLow)}</b> \u00b7 {data.length} {'\u6b21\u5df2\u91c7\u96c6\u62a5\u4ef7'}</div>
      <Trend data={data}/>
      <small>{'\u4ec5\u663e\u793a\u672c\u7ad9\u5b9e\u9645\u91c7\u96c6\u7684\u4ef7\u683c\uff0c\u8d85\u8fc7 36 \u5c0f\u65f6\u7684\u89c2\u6d4b\u95f4\u9694\u4f1a\u65ad\u5f00\u3002'}</small>
    </> : <Box>{data.length ? `${'\u76ee\u524d\u4ec5\u6709\u4e00\u6b21\u5386\u53f2\u4ef7\u683c\u89c2\u6d4b'} \u00b7 ${data[0].date} \u00b7 ${money(data[0].price)}` : '\u672c\u7ad9\u6682\u65e0\u8be5\u5546\u5e97\u7684\u5386\u53f2\u4ef7\u683c\u8bb0\u5f55\u3002'}</Box>}
  </section>
}
function RatingCard({ title, value, description, date, provider, channel, url, linkLabel, note }) {
  return <span className="rating-card">
    <small className="rating-label">{title}</small>
    <b>{value}</b>
    <small>{description}</small>
    {note && <small className="rating-note">{note}</small>}
    <small className="rating-date">{date ? String(date).slice(0, 10) + ' 采集' : '采集日期未知'}</small>
    <small className="rating-channel">采集渠道：{channel}</small>
    <small className="rating-source">{url
      ? <a href={url} target="_blank" rel="noreferrer">{linkLabel} <ArrowUpRight size={13}/></a>
      : <span>评分来源：{provider}</span>}</small>
  </span>
}

function Detail({ home, id }) {
  const { meta } = home
  const part = shard(id)
  const loadPart = (type) => meta[type].includes(part) ? feed(type + '/' + part).then((data) => data[id] || []) : Promise.resolve([])
  const local = useLoad(() => loadPart('offers'), id)
  const history = useLoad(() => loadPart('history'), id)
  const rawg = useLoad(() => (meta.rawg || []).includes(part)
    ? feed('rawg/' + part).then((data) => data[id] || null)
    : Promise.resolve(null), id).value
  const live = useLoad(() => meta.demo ? Promise.resolve(null) : liveGame(id, meta.names), id)
  const [mode, setMode] = useState('auto')
  const snapshots = useMemo(() => [...(local.value || [])].sort((a, b) => a.price - b.price), [local.value])
  const latest = live.value
  const useLive = !!latest?.offers.length && mode !== 'snapshot'
  const offers = useLive ? latest.offers : snapshots
  const game = snapshots[0] || latest?.info
  const best = offers[0]
  const snapshotRating = snapshots.filter((item) => item.playerRating != null && item.ratingCount > 0).sort((a,b) => b.ratingCount - a.ratingCount)[0]
  const snapshotMetacritic = snapshots.find((item) => item.metacritic != null)
  const upstreamLow = num(latest?.low?.price)
  const historyPoints = history.value || []
  const recordedLowPoint = historyPoints.reduce(
    (bestPoint, point) => !bestPoint || point.price < bestPoint.price ? point : bestPoint,
    null,
  )
  const recordedLow = recordedLowPoint?.price ?? null
  const distanceFromUpstreamLow = upstreamLow != null && best ? best.price - upstreamLow : null
  const snapshotScore = snapshots.filter((item) => item.score != null).sort((a, b) => b.score - a.score)[0]
  const back = <button className="back" onClick={() => window.history.state?.inside ? window.history.back() : go('/')}><ArrowLeft size={16}/>{'\u8fd4\u56de'}</button>
  if (!game) return <>{back}<Box>{local.failed || live.failed ? '\u6682\u65f6\u65e0\u6cd5\u83b7\u53d6\u8be5\u6e38\u620f\u62a5\u4ef7\uff0c\u8bf7\u7a0d\u540e\u91cd\u8bd5\u3002' : '\u6b63\u5728\u52a0\u8f7d\u62a5\u4ef7\u2026'}</Box></>
  return <>
    {back}
    <section className="detailTop"><Art d={game} fallback={rawg?.scope === 'PRODUCT' ? rawg.image : null}/><div><small>{game.name !== game.english ? game.english : '\u6e38\u620f\u6bd4\u4ef7'}</small><h1>{game.name}</h1><div className="cash"><b>{money(best?.price)}</b><Off v={best?.discount}/></div><p>{best ? `${best.store} \u00b7 ${useLive ? '\u5f53\u524d\u6700\u4f4e\u62a5\u4ef7' : '\u6700\u65b0\u6709\u6548\u8bb0\u5f55'}` : '\u76ee\u524d\u6ca1\u6709\u6709\u6548\u62a5\u4ef7'}</p></div></section>
    {(snapshotRating || snapshotMetacritic || rawg?.rating != null) && <div className="detail-ratings">
      {snapshotRating && <RatingCard
        title="Steam 玩家好评率"
        value={snapshotRating.playerRating.toFixed(0) + '%'}
        description={snapshotRating.ratingCount.toLocaleString() + ' 条评价'}
        date={snapshotRating.scoreDate || meta.date}
        provider="Steam" channel="CheapShark"
        url={snapshotRating.steamSourceUrl} linkLabel="查看 Steam 评价"
      />}
      {snapshotMetacritic && <RatingCard
        title="Metacritic 媒体评分" value={snapshotMetacritic.metacritic + '/100'}
        description="媒体综合评价"
        date={snapshotMetacritic.scoreDate || meta.date}
        provider="Metacritic" channel="CheapShark"
        url={snapshotMetacritic.metacriticSourceUrl} linkLabel="查看 Metacritic 评分"
      />}
      {rawg && rawg.rating != null && <RatingCard
        title={rawg.scope === 'BASE_REFERENCE' ? 'RAWG 本体参考评分' : 'RAWG 玩家评分'}
        value={rawg.rating.toFixed(2) + '/5'}
        description={rawg.rating_count.toLocaleString() + ' 条评价'}
        date={rawg.observed_at}
        provider="RAWG" channel="RAWG"
        url={ratingSourceUrl(rawg.source_url, 'rawg')} linkLabel="查看 RAWG 评价"
        note={rawg.scope === 'BASE_REFERENCE' ? rawg.rawg_name + ' · 非当前版本独立评分' : null}
      />}
    </div>}
    {rawg && <div className="rawg-info">
      {rawg.scope === 'BASE_REFERENCE' && <small>以下为游戏本体信息：{rawg.rawg_name}</small>}
      {rawg.genres?.length > 0 && <span>类型：{rawg.genres.join('、')}</span>}
      {rawg.publishers?.length > 0 && <span>发行商：{rawg.publishers.join('、')}</span>}
      {rawg.released && <span>发售日期：{rawg.released}</span>}
      <a href={rawg.source_url} target="_blank" rel="noreferrer">数据来源：RAWG</a>
    </div>}
    {live.failed && <div className="hint">{snapshots.length ? `\u5b9e\u65f6\u67e5\u8be2\u5931\u8d25\uff0c\u663e\u793a\u622a\u81f3 ${String(meta.date).slice(0, 10)} \u7684\u6700\u65b0\u6709\u6548\u8bb0\u5f55\u3002` : '\u5b9e\u65f6\u67e5\u8be2\u5931\u8d25\uff0c\u5f53\u524d\u6ca1\u6709\u53ef\u7528\u7684\u672c\u5730\u62a5\u4ef7\u3002'}</div>}
    {!meta.demo && !live.failed && !latest && <div className="hint">{'\u6b63\u5728\u67e5\u8be2\u5404\u5546\u5e97\u62a5\u4ef7\u2026'}</div>}
    {latest && !latest.offers.length && <div className="hint">{'\u5b9e\u65f6\u67e5\u8be2\u672a\u8fd4\u56de\u6709\u6548\u62a5\u4ef7\u3002\u4e0b\u65b9\u663e\u793a\u6700\u65b0\u5df2\u8bb0\u5f55\u4fe1\u606f\u4f9b\u53c2\u8003\u3002'}</div>}
    <div className="stats detail-stats">
      <div><small>{'\u5f53\u524d\u6700\u4f4e\u552e\u4ef7'}</small><b>{money(best?.price)}</b><small>{best?.store || '\u2014'}</small></div>
      <div><small>{'\u8ddd\u5386\u53f2\u6700\u4f4e\u4ef7'}</small><b>{distanceFromUpstreamLow == null ? '\u2014' : money(Math.abs(distanceFromUpstreamLow))}</b><small>{upstreamLow == null ? '\u6682\u65e0\u4e0a\u6e38\u5386\u53f2\u6700\u4f4e\u4ef7' : `\u4e0a\u6e38\u5386\u53f2\u6700\u4f4e\u4ef7 ${money(upstreamLow)}`}</small></div>
      <div><small>{'\u672c\u7ad9\u8bb0\u5f55\u6700\u4f4e\u4ef7'}</small><b>{recordedLow == null ? '\u2014' : money(recordedLow)}</b><small>{recordedLowPoint ? `${recordedLowPoint.store} · ${recordedLowPoint.date} · ${historyPoints.length} \u6761\u89c2\u6d4b` : '\u6682\u65e0\u5386\u53f2\u89c2\u6d4b'}</small></div>
      <div><small>{'\u63a8\u8350\u6307\u6570'}</small><b>{snapshotScore?.score.toFixed(1) ?? '\u2014'}</b><small>{snapshotScore ? `${'\u5bf9\u5e94\u62a5\u4ef7'} ${snapshotScore.store} \u00b7 ${String(meta.date).slice(0, 10)}` : '\u6682\u65e0\u8bc4\u5206\u8bb0\u5f55'}</small></div>
    </div>
    {snapshotScore && useLive && snapshotScore.store !== best?.store && <p className="hint">{'\u63a8\u8350\u6307\u6570\u662f\u5386\u53f2\u6570\u4ed3\u8bb0\u5f55\uff0c\u5bf9\u5e94'} {snapshotScore.store} {'\u5728'} {String(meta.date).slice(0, 10)} {'\u7684\u8bc4\u5206\uff0c\u4e0d\u662f\u5f53\u524d\u6700\u4f4e\u62a5\u4ef7\u7684\u5b9e\u65f6\u8bc4\u5206\u3002'}</p>}
    <section className="panel"><div className="bar"><h2><TicketPercent/>{'\u5546\u5e97\u62a5\u4ef7'}</h2>{latest?.offers.length > 0 && snapshots.length > 0 && <div className="tabs"><button className={useLive ? 'chosen' : ''} onClick={() => setMode('auto')}>{'\u5b9e\u65f6\u6bd4\u4ef7'}</button><button className={!useLive ? 'chosen' : ''} onClick={() => setMode('snapshot')}>{'\u4e0a\u6b21\u6709\u6548\u8bb0\u5f55'}</button></div>}</div>
      <small>{useLive ? `${'\u67e5\u8be2\u65f6\u95f4'} ${new Date(latest.at).toLocaleString('zh-CN')}` : `${'\u6570\u636e\u66f4\u65b0\u4e8e'} ${String(meta.date).slice(0, 10)}`}</small>
      <div className="offers"><div className="offer headings"><span>{'\u5546\u5e97'}</span><span>{'\u539f\u4ef7'}</span><span>{'\u6298\u6263'}</span><span>{'\u552e\u4ef7'}</span><span>{'\u5546\u5e97\u94fe\u63a5'}</span></div>{offers.map((offer) => <div className="offer" key={`${offer.sid}-${offer.deal}`}><strong>{offer.store}{offer.price === best?.price && <em>{'\u6700\u4f4e'}</em>}</strong><del>{money(offer.original)}</del><span><Off v={offer.discount}/></span><b>{money(offer.price)}</b>{offer.deal && !meta.demo ? <a target="_blank" rel="noreferrer" href={redirect(offer.deal)}>{'\u53bb\u5546\u5e97\u67e5\u770b'} <ArrowUpRight size={14}/></a> : <small>?</small>}</div>)}</div>
      {!offers.length && <Box>{'\u8fd9\u6761\u62a5\u4ef7\u6682\u65f6\u6ca1\u6709\u5546\u5e97\u6570\u636e\u3002'}</Box>}
      <small>{'\u4ef7\u683c\u5355\u4f4d\u4e3a\u7f8e\u5143\u3002\u5b9e\u9645\u552e\u4ef7\u53ca\u6d3b\u52a8\u6761\u4ef6\u8bf7\u4ee5\u5546\u5e97\u9875\u9762\u4e3a\u51c6\u3002'}</small>
    </section>
    {history.failed ? <Box>{'\u5386\u53f2\u4ef7\u683c\u6682\u65f6\u65e0\u6cd5\u52a0\u8f7d\uff0c\u8bf7\u7a0d\u540e\u91cd\u8bd5\u3002'}</Box> : history.value ? <History points={history.value} offers={offers} names={meta.names}/> : <Box>{'\u6b63\u5728\u52a0\u8f7d\u5386\u53f2\u4ef7\u683c\u2026'}</Box>}
  </>
}
function Bars({ title, rows }) {
  const max = Math.max(1, ...rows.map((x) => x[1]))
  return (
    <section className="panel">
      <h2>{title}</h2>
      {rows.map(([k, v]) => (
        <div key={k} className="meter">
          <span>{k}</span>
          <div>
            <i style={{ width: (100 * v) / max + '%' }} />
          </div>
          <b>{v}</b>
        </div>
      ))}
    </section>
  )
}
function Market({ home }) {
  const { value, failed } = useLoad(() => feed('market'), 'market')
  const labels = (values) => values.map((name) => name)
  return <>
    <div className="bar"><h1>{'\u4f18\u60e0\u8d8b\u52bf'}</h1><Time meta={home.meta}/></div>
    <small>{'\u4ef7\u683c\u5206\u5e03\u6309\u6bcf\u6b3e\u6e38\u620f\u7684\u6700\u4f4e\u5df2\u91c7\u96c6\u62a5\u4ef7\u7edf\u8ba1\uff1b\u5546\u5e97\u62a5\u4ef7\u548c\u6298\u6263\u5206\u5e03\u6309\u5355\u6761\u62a5\u4ef7\u7edf\u8ba1\uff0c\u540c\u4e00\u6e38\u620f\u7684\u4e0d\u540c\u5546\u5e97\u5206\u522b\u8ba1\u6570\u3002'}</small>
    <div className="stats">{[['\u5f53\u524d\u62a5\u4ef7', home.meta.counts[0]], ['\u4e0d\u540c\u6e38\u620f', home.meta.counts[1]], ['\u6709\u62a5\u4ef7\u7684\u5546\u5e97', home.meta.counts[2]]].map(([label, count]) => <div key={label}><small>{label}</small><b>{count.toLocaleString()}</b></div>)}</div>
    {value ? <div className="market">
      <Bars title={'\u5404\u5546\u5e97\u62a5\u4ef7\u6570\u91cf'} rows={value.shops}/>
      <div><Bars title={'\u4ef7\u683c\u5206\u5e03 \u00b7 USD'} rows={labels(['\u4f4e\u4e8e $5', '$5\u201310', '$10\u201320', '$20\u201340', '$40 \u53ca\u4ee5\u4e0a']).map((label, i) => [label, value.prices[i]])}/>
        <Bars title={'\u6298\u6263\u5206\u5e03'} rows={labels(['\u4f4e\u4e8e 25%', '25\u201350%', '50\u201375%', '75% \u53ca\u4ee5\u4e0a']).map((label, i) => [label, value.discounts[i]])}/>
      </div>
      {value.daily.length > 1 ? <section className="panel wide"><h2>{'\u6bcf\u65e5\u62a5\u4ef7\u6570\u91cf'}</h2><Trend data={value.daily} prices={false}/></section> : <Box>{'\u76ee\u524d\u53ea\u6709\u4e00\u5929\u7684\u5b9e\u9645\u62a5\u4ef7\u6570\u636e\uff0c\u6682\u65f6\u65e0\u6cd5\u5c55\u793a\u8d8b\u52bf\u3002'}</Box>}
    </div> : <Box>{failed ? '\u4f18\u60e0\u6570\u636e\u6682\u65f6\u65e0\u6cd5\u52a0\u8f7d\u3002' : '\u6b63\u5728\u52a0\u8f7d\u4f18\u60e0\u6570\u636e\u2026'}</Box>}
  </>
}
function App() {
  const [path, set] = useState(location.hash.slice(1) || '/')
  useEffect(() => {
    const change = () => {
      window.history.replaceState({ inside: true }, '')
      set(location.hash.slice(1) || '/')
      window.scrollTo(0, 0)
    }
    window.addEventListener('hashchange', change)
    return () => window.removeEventListener('hashchange', change)
  }, [])
  const { value: home, failed } = useLoad(() => feed('home'), 'home')
  const [, view, param] = path.split('/')
  let term = ''
  try {
    term = decodeURIComponent(param || '')
  } catch {}
  const id = view === 'game' && /^\d{1,24}$/.test(param) ? param : null
  const active = id ? 'search' : view
  return (
    <>
      <header>
        <div className="wrap head">
          <a className="brand" href="#/">
            <span>
              <Gamepad2 strokeWidth={2.6} />
            </span>
            DealScope
          </a>
          <nav>
            {[
              ['', '\u53d1\u73b0\u4f18\u60e0'],
              ['search', '\u6e38\u620f\u6bd4\u4ef7'],
              ['market', '\u4f18\u60e0\u8d8b\u52bf'],
            ].map(([key, t]) => (
              <a
                key={key}
                href={'#/' + key}
                className={active === key ? 'on' : ''}
              >
                {t}
              </a>
            ))}
          </nav>
          <small className="badge">
            {home?.meta.demo && <span>{'\u6a21\u62df\u6570\u636e'}</span>}
            <span>USD</span>
          </small>
        </div>
      </header>
      <main className="wrap">
        {!home ? (
          <Box>
            {failed
              ? '\u6570\u636e\u6682\u65f6\u65e0\u6cd5\u52a0\u8f7d\uff0c\u8bf7\u7a0d\u540e\u91cd\u8bd5\u3002'
              : '\u6b63\u5728\u52a0\u8f7d\u6e38\u620f\u62a5\u4ef7\u2026'}
          </Box>
        ) : id ? (
          <Detail key={id} id={id} home={home} />
        ) : view === 'search' ? (
          <Results key={term} home={home} term={term} />
        ) : view === 'market' ? (
          <Market home={home} />
        ) : (
          <Home home={home} />
        )}
      </main>
      <footer className="wrap">
        DealScope · {'\u62a5\u4ef7\u6765\u81ea CheapShark\uff0c\u8de8\u5e97\u6bd4\u4ef7\u57fa\u4e8e\u5f53\u6b21\u5df2\u91c7\u96c6\u7684\u5546\u5e97\u62a5\u4ef7\uff1b\u4ef7\u683c\u4ee5 USD \u7f8e\u5143\u8ba1\uff0c\u5b9e\u9645\u552e\u4ef7\u8bf7\u4ee5\u5546\u5e97\u9875\u9762\u4e3a\u51c6\u3002'}
      </footer>
    </>
  )
}
createRoot(document.getElementById('root')).render(<App />)
