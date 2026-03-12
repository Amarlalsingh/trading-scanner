'use client'

interface HeatSector { name: string; change: number; pe: number | null }

export default function SectorHeatmap({ sectors, rsPeriod, rsFilter, onFilter }: {
  sectors: { sector: string; daily_change: number; pe: number | null; weekly_changes: number[]; changes?: Record<string, number> }[]
  rsPeriod: string
  rsFilter: string
  onFilter: (name: string) => void
}) {
  const heatSectors: HeatSector[] = sectors
    .filter(s => s.sector !== 'Nifty 50' && !s.sector.includes('Midcap') && !s.sector.includes('Smallcap'))
    .map(s => {
      const chg = s.changes?.[rsPeriod] ?? s.weekly_changes?.[0] ?? s.daily_change ?? 0
      return { name: s.sector.replace(/^(Nifty |NIFTY )/, ''), change: chg, pe: s.pe }
    })
    .sort((a, b) => Math.abs(b.change) - Math.abs(a.change))

  if (!heatSectors.length) return null

  const maxChg = Math.max(...heatSectors.map(s => Math.abs(s.change)), 0.5)
  const heatColor = (v: number) => {
    const intensity = Math.min(Math.abs(v) / maxChg, 1)
    return v >= 0 ? `rgba(34,197,94,${0.35 + intensity * 0.55})` : `rgba(239,68,68,${0.35 + intensity * 0.55})`
  }

  // Weighted treemap rows
  const totalWeight = heatSectors.reduce((a, s) => a + Math.abs(s.change) + 0.5, 0)
  const targetRowWeight = totalWeight / Math.ceil(heatSectors.length / 4)
  const rows: HeatSector[][] = []
  let row: HeatSector[] = [], rowWeight = 0
  for (const s of heatSectors) {
    row.push(s); rowWeight += Math.abs(s.change) + 0.5
    if (rowWeight >= targetRowWeight && row.length >= 2) { rows.push(row); row = []; rowWeight = 0 }
  }
  if (row.length) rows.push(row)

  return (
    <div className="rounded-xl border border-[var(--border)] bg-[var(--surface)] p-4 h-[480px] flex flex-col">
      <div className="flex items-center mb-3">
        <span className="text-label font-semibold uppercase tracking-wide text-[var(--text-muted)]">Sector Heatmap</span>
        <span className="text-[9px] text-[var(--text-muted)] opacity-40 ml-2">{rsPeriod.toUpperCase()} change</span>
      </div>
      <div className="flex-1 flex flex-col gap-1 min-h-0">
        {rows.map((r, ri) => {
          const rTotal = r.reduce((a, s) => a + Math.abs(s.change) + 0.5, 0)
          return (
            <div key={ri} className="flex gap-1 flex-1 min-h-0">
              {r.map(s => (
                <button key={s.name} onClick={() => onFilter(s.name)} title={s.name}
                  className={`rounded-md transition border flex flex-col items-center justify-center overflow-hidden min-w-0 ${rsFilter === s.name ? 'border-accent/50 ring-1 ring-accent/30' : 'border-transparent'}`}
                  style={{ backgroundColor: heatColor(s.change), flex: (Math.abs(s.change) + 0.5) / rTotal }}>
                  <div className="text-[9px] font-medium px-1 leading-tight text-center line-clamp-2" style={{ color: '#fff', textShadow: '0 1px 3px rgba(0,0,0,0.5)' }}>{s.name}</div>
                  <div className="text-[14px] font-mono font-bold" style={{ color: '#fff', textShadow: '0 1px 3px rgba(0,0,0,0.5)' }}>
                    {s.change >= 0 ? '+' : ''}{s.change.toFixed(1)}%
                  </div>
                </button>
              ))}
            </div>
          )
        })}
      </div>
    </div>
  )
}
