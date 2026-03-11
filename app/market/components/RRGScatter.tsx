'use client'
import { useState } from 'react'

interface RotationDatum { name: string; rs: number; mom: number; quadrant: string; change: number }

export default function RRGScatter({ data, rsFilter, onFilter }: {
  data: RotationDatum[]
  rsFilter: string
  onFilter: (name: string) => void
}) {
  const [hover, setHover] = useState<string | null>(null)
  const W = 320, H = 260, PAD = 36, PADT = 12
  const plotW = W - PAD * 2, plotH = H - PAD - PADT
  const maxAbs = Math.max(...data.map(d => Math.max(Math.abs(d.rs), Math.abs(d.mom))), 1)
  const range = Math.ceil(maxAbs) + 1
  const scaleX = (v: number) => PAD + (v + range) / (range * 2) * plotW
  const scaleY = (v: number) => PADT + (range - v) / (range * 2) * plotH
  const cx = scaleX(0), cy = scaleY(0)

  const quadBg = [
    { x: PAD, y: PADT, w: cx - PAD, h: cy - PADT, fill: 'rgba(59,130,246,0.06)' },
    { x: cx, y: PADT, w: PAD + plotW - cx, h: cy - PADT, fill: 'rgba(34,197,94,0.06)' },
    { x: PAD, y: cy, w: cx - PAD, h: PADT + plotH - cy, fill: 'rgba(239,68,68,0.06)' },
    { x: cx, y: cy, w: PAD + plotW - cx, h: PADT + plotH - cy, fill: 'rgba(234,179,8,0.06)' },
  ]
  const quadLabels = [
    { text: 'Improving', x: PAD + 4, y: PADT + 12, anchor: 'start' as const, color: 'rgba(59,130,246,0.35)' },
    { text: 'Leading', x: PAD + plotW - 4, y: PADT + 12, anchor: 'end' as const, color: 'rgba(34,197,94,0.35)' },
    { text: 'Lagging', x: PAD + 4, y: PADT + plotH - 4, anchor: 'start' as const, color: 'rgba(239,68,68,0.35)' },
    { text: 'Weakening', x: PAD + plotW - 4, y: PADT + plotH - 4, anchor: 'end' as const, color: 'rgba(234,179,8,0.35)' },
  ]

  const tickStep = range > 20 ? 10 : range > 10 ? 5 : range > 5 ? 2 : 1
  const ticks: number[] = []
  for (let i = -range; i <= range; i += tickStep) if (i !== 0) ticks.push(i)

  const dotColor = (q: string) => q === 'leading' ? '#22c55e' : q === 'improving' ? '#3b82f6' : q === 'weakening' ? '#eab308' : '#ef4444'

  return (
    <div className="flex-1 flex flex-col">
      <svg viewBox={`0 0 ${W} ${H}`} className="w-full flex-1" style={{ minHeight: 220 }} onMouseLeave={() => setHover(null)}>
        {quadBg.map((q, i) => <rect key={i} x={q.x} y={q.y} width={q.w} height={q.h} fill={q.fill} />)}

        {ticks.map(t => (
          <g key={t} opacity={0.12}>
            <line x1={scaleX(t)} y1={PADT} x2={scaleX(t)} y2={PADT + plotH} stroke="var(--text-muted)" strokeWidth={0.5} strokeDasharray="2,3" />
            <line x1={PAD} y1={scaleY(t)} x2={PAD + plotW} y2={scaleY(t)} stroke="var(--text-muted)" strokeWidth={0.5} strokeDasharray="2,3" />
          </g>
        ))}

        <line x1={PAD} y1={cy} x2={PAD + plotW} y2={cy} stroke="var(--text-muted)" strokeWidth={0.75} opacity={0.4} />
        <line x1={cx} y1={PADT} x2={cx} y2={PADT + plotH} stroke="var(--text-muted)" strokeWidth={0.75} opacity={0.4} />
        <text x={PAD + plotW} y={cy - 5} textAnchor="end" fontSize={9} fill="var(--text-muted)" opacity={0.5}>RS →</text>
        <text x={cx + 5} y={PADT + 10} fontSize={9} fill="var(--text-muted)" opacity={0.5}>Momentum ↑</text>

        {ticks.map(t => (
          <g key={`t${t}`}>
            <text x={scaleX(t)} y={PADT + plotH + 12} textAnchor="middle" fontSize={8} fill="var(--text-muted)" opacity={0.4}>{t > 0 ? `+${t}` : t}</text>
            <text x={PAD - 5} y={scaleY(t) + 3} textAnchor="end" fontSize={8} fill="var(--text-muted)" opacity={0.4}>{t > 0 ? `+${t}` : t}</text>
          </g>
        ))}

        {quadLabels.map((l, i) => (
          <text key={i} x={l.x} y={l.y} textAnchor={l.anchor} fontSize={9} fontWeight={600} fill={l.color}>{l.text}</text>
        ))}

        {data.map(d => {
          const x = scaleX(d.rs), y = scaleY(d.mom)
          const c = dotColor(d.quadrant)
          const isSelected = rsFilter === d.name
          const isHovered = hover === d.name
          const showLabel = isSelected || isHovered
          // Flip tooltip left if dot is in right half of chart
          const flipLeft = x > PAD + plotW / 2
          const tx = flipLeft ? x - 8 : x + 8
          const tAnchor = flipLeft ? 'end' : 'start'
          const rectX = flipLeft ? tx - Math.max(d.name.length * 5.5 + 8, 50) : tx
          return (
            <g key={d.name} className="cursor-pointer"
              onMouseEnter={() => setHover(d.name)} onClick={() => onFilter(d.name)}>
              <circle cx={x} cy={y} r={12} fill="transparent" />
              {isSelected && <circle cx={x} cy={y} r={10} fill={c} opacity={0.15} />}
              <circle cx={x} cy={y} r={isSelected ? 5 : isHovered ? 5 : 3.5} fill={c} opacity={0.9}
                stroke={showLabel ? 'var(--surface)' : 'none'} strokeWidth={1.5} />
              {showLabel && (
                <g>
                  <rect x={rectX} y={y - 22} width={Math.max(d.name.length * 5.5 + 8, 50)} height={28} rx={4}
                    fill="var(--surface)" stroke="var(--border)" strokeWidth={0.5} opacity={0.95} />
                  <text x={tx} y={y - 10} textAnchor={tAnchor} fontSize={8.5} fontWeight={600} fill="var(--text)">{d.name}</text>
                  <text x={tx} y={y} textAnchor={tAnchor} fontSize={7.5} fill="var(--text-muted)">
                    RS {d.rs >= 0 ? '+' : ''}{d.rs}% · Momentum {d.mom >= 0 ? '+' : ''}{d.mom}
                  </text>
                </g>
              )}
            </g>
          )
        })}
      </svg>
    </div>
  )
}
