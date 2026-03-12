'use client'

interface FiiDiiEntry { date?: string; fii_net?: number; dii_net?: number; fii_buy?: number; fii_sell?: number; dii_buy?: number; dii_sell?: number }

export default function FiiDiiPanel({ data }: { data: FiiDiiEntry[] }) {
  if (!data.length) return null
  const today = data[0] || {}
  const week = data.slice(0, 5)
  const month = data.slice(0, 22)
  const sum = (arr: FiiDiiEntry[], key: keyof FiiDiiEntry) => Math.round(arr.reduce((a, d) => a + (Number(d[key]) || 0), 0))
  const fiiWeek = sum(week, 'fii_net'), diiWeek = sum(week, 'dii_net')
  const fiiMonth = sum(month, 'fii_net'), diiMonth = sum(month, 'dii_net')
  const fmt = (v: number) => {
    const abs = Math.abs(v)
    const s = abs >= 10000 ? `${(abs / 1000).toFixed(0)}K` : abs >= 1000 ? `${(abs / 1000).toFixed(1)}K` : `${abs}`
    return `${v >= 0 ? '+' : '-'}₹${s} Cr`
  }
  const fiiStreak = data.findIndex(d => (d.fii_net || 0) >= 0)
  const diiStreak = data.findIndex(d => (d.dii_net || 0) <= 0)
  const summary = (today.fii_net ?? 0) < 0 && (today.dii_net ?? 0) > 0 ? 'FII selling, DII absorbing'
    : (today.fii_net ?? 0) > 0 && (today.dii_net ?? 0) > 0 ? 'Both FII & DII buying — strong inflows'
    : (today.fii_net ?? 0) > 0 && (today.dii_net ?? 0) < 0 ? 'FII buying, DII booking profits'
    : 'Both FII & DII selling — risk-off'

  const rows = [
    { label: 'Today', fii: today.fii_net || 0, dii: today.dii_net || 0 },
    { label: 'Week', fii: fiiWeek, dii: diiWeek },
    { label: 'Month', fii: fiiMonth, dii: diiMonth },
  ]
  const maxBar = Math.max(...rows.flatMap(r => [Math.abs(r.fii), Math.abs(r.dii)]), 1)

  return (
    <div className="rounded-xl border border-[var(--border)] bg-[var(--surface)] p-4 h-[480px] flex flex-col justify-center">
      <div className="flex items-center mb-3">
        <span className="text-label font-semibold uppercase tracking-wide text-[var(--text-muted)]">FII / DII Flows</span>
        {fiiStreak > 1 && <span className="ml-2 text-[9px] text-bear opacity-60">FII {fiiStreak}d sell</span>}
        {diiStreak > 1 && <span className="ml-2 text-[9px] text-bull opacity-60">DII {diiStreak}d buy</span>}
      </div>
      <div className="space-y-3">
        {rows.map(r => (
          <div key={r.label}>
            <div className="text-[9px] text-[var(--text-muted)] uppercase mb-1">{r.label}</div>
            {[{ label: 'FII', val: r.fii }, { label: 'DII', val: r.dii }].map(f => (
              <div key={f.label} className="flex items-center gap-2 h-5">
                <span className="text-[9px] text-[var(--text-muted)] w-6">{f.label}</span>
                <div className="flex-1 h-2 bg-[var(--surface-light)] rounded-full overflow-hidden">
                  <div className={`h-full rounded-full ${f.val >= 0 ? 'bg-bull/60' : 'bg-bear/60'}`}
                    style={{ width: `${Math.min(Math.abs(f.val) / maxBar * 100, 100)}%` }} />
                </div>
                <span className={`text-[10px] font-mono font-semibold w-[72px] text-right ${f.val >= 0 ? 'text-bull' : 'text-bear'}`}>{fmt(f.val)}</span>
              </div>
            ))}
          </div>
        ))}
      </div>
      <div className="text-[10px] text-[var(--text-muted)] mt-2 opacity-60">{summary}</div>
    </div>
  )
}
