'use client'

import { useEffect, useMemo, useState } from 'react'
import StockChart from '../components/StockChart'
import { fetchCDN } from '../lib/cdn'

// Data: api/ipo_picks.json, written every trading evening by backend-python/scripts/ipo_picks.py.

interface IpoEvent { date: string; what: 'raise' | 'half' | 'stop' | 'target'; price: number }
interface IpoRow {
  symbol: string
  name: string
  listed: string
  status: 'BUY' | 'WATCH' | 'BASE' | 'OPEN' | 'CLOSED'
  close: number
  base_high: number
  base_low: number
  base_until: string
  to_go_pct?: number
  broke_low?: boolean
  signal_date?: string
  entry?: number
  entry_date?: string
  stop?: number
  t1?: number
  t2?: number
  half_sold?: boolean
  gain_pct?: number
  ret_pct?: number
  exit_date?: string
  exit_px?: number
  why?: string
  events?: IpoEvent[]
}
interface IpoPicks {
  as_of: string
  for_session: string
  buys: IpoRow[]
  near: IpoRow[]
  watch: IpoRow[]
  base: IpoRow[]
  open: IpoRow[]
  closed: IpoRow[]
}

const px = (p?: number | null) => p == null ? '–' : `₹${p.toLocaleString('en-IN', { minimumFractionDigits: p >= 1000 ? 0 : 2, maximumFractionDigits: p >= 1000 ? 0 : 2 })}`
const pct = (v?: number) => v == null ? '' : `${v >= 0 ? '+' : ''}${v.toFixed(1)}%`

function day(iso?: string, year = false): string {
  if (!iso) return '–'
  const [y, m, d] = iso.split('-').map(Number)
  return new Date(y, m - 1, d).toLocaleDateString('en-IN', { day: 'numeric', month: 'short', ...(year ? { year: 'numeric' } : { weekday: 'short' }) })
}

function detail(r: IpoRow): string {
  if (r.status === 'BUY') return `Stop-loss ${px(r.stop)}`
  if (r.status === 'OPEN') return `Bought ${px(r.entry)} · stop-loss ${px(r.stop)}${r.half_sold ? ' · half sold' : ''}`
  if (r.status === 'CLOSED') return `${day(r.exit_date)} · ${r.why === 'target' ? 'second target reached' : r.half_sold ? 'half sold at first target, rest stopped' : 'stop-loss hit'}`
  if (r.status === 'BASE') return `First 3 weeks end ${day(r.base_until)}`
  return `Needs a close above ${px(r.base_high)}${r.broke_low ? ' · has been below its 3-week low' : ''}`
}

function Row({ r, selected, onSelect }: { r: IpoRow; selected: boolean; onSelect: (r: IpoRow) => void }) {
  const right = r.status === 'OPEN' ? r.gain_pct : r.status === 'CLOSED' ? r.ret_pct : undefined
  return (
    <button onClick={() => onSelect(r)} aria-pressed={selected}
      className={`w-full text-left px-3 py-2 border-b border-[var(--border)]/60 transition ${selected ? 'bg-[var(--surface-light)]' : 'hover:bg-[var(--surface-light)]/50'}`}>
      <div className="flex items-baseline gap-2">
        <span className="font-semibold text-body">{r.symbol}</span>
        <span className="text-label text-[var(--text-muted)] truncate">{r.name}</span>
        <span className="ml-auto font-mono text-body whitespace-nowrap">
          {right != null ? <span className={right >= 0 ? 'text-bull' : 'text-bear'}>{pct(right)}</span>
            : r.to_go_pct != null ? <span className="text-[var(--text-muted)]">{r.to_go_pct.toFixed(1)}% to go</span> : px(r.close)}
        </span>
      </div>
      <div className="text-label text-[var(--text-muted)]">{detail(r)} · listed {day(r.listed, true)}</div>
    </button>
  )
}

function Section({ title, note, rows, tone, fold, selected, onSelect }: {
  title: string; note?: string; rows: IpoRow[]; tone?: string; fold?: boolean; selected?: string; onSelect: (r: IpoRow) => void
}) {
  if (!rows.length) return null
  const body = (
    <>
      {note && <p className="px-3 pb-1.5 text-label text-[var(--text-muted)] leading-snug">{note}</p>}
      {rows.map(r => <Row key={r.symbol} r={r} selected={selected === r.symbol} onSelect={onSelect} />)}
    </>
  )
  const head = <span className={`text-title font-semibold ${tone || ''}`}>{title} <span className="font-normal text-[var(--text-muted)]">{rows.length}</span></span>
  return fold
    ? <details><summary className="px-3 pt-3 pb-1.5 cursor-pointer">{head}</summary>{body}</details>
    : <section><h2 className="px-3 pt-3 pb-1">{head}</h2>{body}</section>
}

function lines(r: IpoRow) {
  const out = [{ price: r.base_high, color: '#3b82f6', label: r.status === 'BASE' ? 'High so far' : '3-week high' }]
  if (r.status === 'BUY' || r.status === 'OPEN') {
    if (r.stop != null) out.push({ price: r.stop, color: '#ef4444', label: 'SL' })
    if (r.entry != null) out.push({ price: r.entry, color: '#6b7280', label: r.status === 'BUY' ? 'Ref (buy at open)' : 'Entry' })
  } else {
    out.push({ price: r.base_low, color: '#ef4444', label: r.status === 'BASE' ? 'Low so far' : '3-week low' })
  }
  return out
}

export default function IpoPage() {
  const [data, setData] = useState<IpoPicks | null>(null)
  const [failed, setFailed] = useState(false)
  const [picked, setPicked] = useState<string | null>(null)
  const [listOpen, setListOpen] = useState(true)

  useEffect(() => { fetchCDN<IpoPicks>('api/ipo_picks.json').then(setData).catch(() => setFailed(true)) }, [])

  const all = useMemo(() => data ? [...data.buys, ...data.near, ...data.open, ...data.base, ...data.watch, ...data.closed] : [], [data])
  const row = all.find(r => r.symbol === picked) || all[0] || null
  const select = (r: IpoRow) => { setPicked(r.symbol); setListOpen(false) }
  const shared = { selected: row?.symbol, onSelect: select }

  if (failed) return <div className="flex items-center justify-center h-[80vh] px-6 text-center text-[var(--text-muted)]">The IPO list isn&apos;t available right now. It is updated every trading evening; please try again later.</div>
  if (!data) return <div className="flex items-center justify-center h-[80vh] text-[var(--text-muted)]">Loading IPO list…</div>

  return (
    <div className="flex h-[calc(100vh-48px)] overflow-hidden relative pb-[44px] md:pb-0">
      <div className="md:hidden fixed bottom-0 left-0 right-0 z-50 bg-[var(--bg)] border-t border-[var(--border)] flex">
        <button onClick={() => setListOpen(true)} className={`flex-1 py-2.5 text-label font-medium ${listOpen ? 'text-accent' : 'text-[var(--text-muted)]'}`}>IPO list</button>
        <button onClick={() => setListOpen(false)} className={`flex-1 py-2.5 text-label font-medium ${!listOpen ? 'text-accent' : 'text-[var(--text-muted)]'}`}>Chart</button>
      </div>

      <div className={`${listOpen ? 'flex' : 'hidden'} md:flex w-full md:w-[380px] flex-shrink-0 flex-col border-r border-[var(--border)] overflow-y-auto`}>
        <div className="px-3 py-3 border-b border-[var(--border)]">
          <h1 className="text-lg font-bold">IPO watchlist</h1>
          <p className="text-label text-[var(--text-muted)]">For {day(data.for_session)}, from the {day(data.as_of)} close</p>
          <details className="mt-1.5 text-body text-[var(--text-muted)] leading-relaxed">
            <summary className="cursor-pointer text-accent">How the rule works</summary>
            <ol className="list-decimal pl-5 mt-1 space-y-1">
              <li>After a stock lists, do nothing for 3 weeks. Note the highest and lowest price of those weeks.</li>
              <li>Buy at the next open after the first close above that high. Each stock is bought only once.</li>
              <li>The stop-loss is the 3-week low. If a month ends close to where it began after a wide swing, the stop-loss moves up to just under that month&apos;s low. It never moves down.</li>
              <li>Sell half at 1.8 times the buying price and the rest at 2 times.</li>
              <li>Stocks that broke out before we posted a buy for them are not shown.</li>
            </ol>
          </details>
        </div>
        {data.buys.length
          ? <Section title="Buy at the next open" tone="text-bull" rows={data.buys} {...shared} />
          : <p className="px-3 py-3 text-body text-[var(--text-muted)] border-b border-[var(--border)]/60">No new breakouts today.</p>}
        <Section title="Close to a breakout" note="Within 10% of the high of their first 3 weeks." rows={data.near} {...shared} />
        <Section title="Open trades" note="Buys we posted on Telegram that are still open. The percentage is the change since the buying price." rows={data.open} {...shared} />
        <Section title="In their first 3 weeks" note="Too early to buy. The range is still forming." rows={data.base} {...shared} />
        <Section title="Further away" fold rows={data.watch} {...shared} />
        <Section title="Closed in the last 90 days" fold rows={data.closed} {...shared} />
        <p className="px-3 py-3 text-label text-[var(--text-muted)] leading-snug">
          Mainboard IPOs of the last 3 years with enough daily trading. Newly listed stocks can fall fast and the stop-losses here are wide. Educational only, not investment advice.
        </p>
      </div>

      <div className={`${listOpen ? 'hidden' : 'flex'} md:flex flex-1 min-w-0 flex-col`}>
        {row && (
          <>
            <div className="px-3 py-2 border-b border-[var(--border)] bg-[var(--surface)]">
              <div className="flex flex-wrap items-baseline gap-x-2">
                <span className="font-semibold text-body">{row.symbol}</span>
                <span className="font-mono text-body">{px(row.close)}</span>
                <span className="text-label text-[var(--text-muted)]">{row.name}</span>
              </div>
              <div className="mt-1 flex flex-wrap gap-x-5 gap-y-1 text-body">
                <span><span className="text-[var(--text-muted)]">3-week high</span> <span className="font-mono">{px(row.base_high)}</span></span>
                <span><span className="text-[var(--text-muted)]">3-week low</span> <span className="font-mono">{px(row.base_low)}</span></span>
                {row.entry != null && <span><span className="text-[var(--text-muted)]">{row.status === 'BUY' ? 'Buy near' : 'Bought'}</span> <span className="font-mono">{px(row.entry)}</span></span>}
                {row.stop != null && row.status !== 'CLOSED' && <span><span className="text-[var(--text-muted)]">Stop-loss</span> <span className="font-mono text-bear">{px(row.stop)}</span></span>}
                {row.entry != null && row.status !== 'CLOSED' && <span><span className="text-[var(--text-muted)]">Sell half / rest at</span> <span className="font-mono text-bull">{px(row.entry * 1.8)} / {px(row.entry * 2)}</span></span>}
                {row.status === 'CLOSED' && <span><span className="text-[var(--text-muted)]">Sold</span> <span className="font-mono">{px(row.exit_px)}</span></span>}
              </div>
            </div>
            <div className="flex-1 min-h-0 p-2">
              <StockChart key={row.symbol} symbol={row.symbol} showPatternOverlaysDefault={false} overlayLines={lines(row)} />
            </div>
          </>
        )}
      </div>
    </div>
  )
}
