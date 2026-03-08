'use client'

import { useState } from 'react'

interface SignalDetail {
  pattern: string
  signal_type: string
  confidence: number | null
  buy_price: number | null
  stop_loss: number | null
  target_price: number | null
  risk_reward: number | null
  detected_on: string
  confirmations: any
  drawing: any
}

function confidenceSummary(c: any, signalType?: string): string {
  if (!c) return ''
  const parts: string[] = []
  const isBuy = signalType === 'BUY'
  const r = c.trend_template_rules
  if (r) {
    if (r['5_above_50'] && r['1_above_150_200'] && r['4_50_above_150_200']) parts.push(isBuy ? 'Above all key SMAs ✓' : 'Above all SMAs — late to sell?')
    else if (r['5_above_50']) parts.push(isBuy ? 'Above 50 SMA' : 'Still above 50 SMA')
    else parts.push(isBuy ? 'Below 50 SMA ⚠' : 'Below 50 SMA ✓')
    if (r['3_200_trending_up']) parts.push(isBuy ? '200 SMA rising ✓' : '200 SMA still rising')
  }
  if (c.pct_from_high != null) parts.push(`${Math.abs(c.pct_from_high)}% from 52W high`)
  if (c.volume_ratio > 1.5) parts.push(isBuy ? `Vol ${c.volume_ratio}x ✓` : `Vol ${c.volume_ratio}x — selling pressure`)
  else if (c.volume_declining) parts.push(isBuy ? 'Vol drying up ✓' : 'Vol drying up')
  else if (c.volume_ratio != null && c.volume_ratio < 0.8) parts.push(isBuy ? 'Low volume ⚠' : 'Low volume')
  if (c.rsi != null) {
    const rsi = c.rsi
    if (isBuy) parts.push(rsi > 70 ? `RSI ${rsi} overbought ⚠` : `RSI ${rsi} ✓`)
    else parts.push(rsi < 30 ? `RSI ${rsi} oversold ⚠` : `RSI ${rsi}`)
  }
  if (c.delivery_strong) parts.push('Strong delivery ✓')
  return parts.join(' · ')
}

export function SignalPanel({ signals, patternStats, activeSignals, onToggleSignal }: {
  signals: SignalDetail[]
  patternStats: Record<string, { win_rate: number; total: number }>
  activeSignals: Set<number>
  onToggleSignal: (i: number) => void
}) {
  const [confTip, setConfTip] = useState<number | null>(null)

  return (
    <div className="flex flex-col divide-y divide-gray-200 dark:divide-gray-800">
      {signals.map((sig, i) => (
        <div key={i}>
          <div onClick={() => onToggleSignal(i)}
            className="flex items-center gap-3 px-4 py-2 cursor-pointer hover:bg-[var(--surface-light)]/50 text-title">
            <span className={`px-1.5 py-0.5 rounded text-label font-bold ${
              sig.signal_type === 'BUY' ? 'bg-bull/15 text-bull' : 'bg-bear/15 text-bear'
            }`}>{sig.signal_type === 'BUY' ? 'Bullish' : 'Bearish'}</span>
            <span className="text-body text-[var(--text-muted)]">{sig.pattern}</span>
            {(() => {
              const norm = sig.pattern.endsWith(' (W)') ? sig.pattern.slice(0, -4) : sig.pattern
              const ps = patternStats[norm]
              return ps && ps.total >= 10 && ps.win_rate >= 30
                ? <span className="text-label font-mono text-bull/70">{ps.win_rate}%</span>
                : null
            })()}
            {sig.drawing?.status && (
              <span className={`px-1.5 py-0.5 rounded text-label font-bold ${
                sig.drawing.status === 'BREAKOUT' ? 'bg-bull/20 text-bull' :
                sig.drawing.status === 'NEAR_BREAKOUT' ? 'bg-yellow-500/20 text-yellow-400' :
                'bg-[var(--surface-light)] text-[var(--text-muted)]'
              }`}>{sig.drawing.status.replace(/_/g, ' ')}</span>
            )}
            {sig.risk_reward && <span className="text-[var(--text-muted)] text-body ml-auto">R:R {sig.risk_reward.toFixed(1)}</span>}
            {sig.confidence != null && (() => {
              const c = sig.confidence
              const label = c >= 0.7 ? 'A' : c >= 0.5 ? 'B' : c >= 0.3 ? 'C' : 'D'
              const color = c >= 0.7 ? 'text-bull' : c >= 0.5 ? 'text-[var(--text)]' : 'text-[var(--text-muted)]'
              return <span className={`text-body font-bold ${color}`}>{label}</span>
            })()}
            <span className={`text-[var(--text-muted)] text-body transition ${activeSignals.has(i) ? 'rotate-180' : ''}`}>▼</span>
          </div>

          {activeSignals.has(i) && (
            <div className="px-4 py-2 bg-[var(--surface-light)]/50 grid grid-cols-2 sm:grid-cols-4 gap-3 text-body">
              {sig.buy_price && <div><span className="text-[var(--text-muted)]">Price</span><br /><span className="font-mono">₹{sig.buy_price}</span></div>}
              {sig.target_price && <div><span className="text-[var(--text-muted)]">{sig.signal_type === 'BUY' ? 'Upside' : 'Downside'}</span><br /><span className={`font-mono ${sig.signal_type === 'BUY' ? 'text-bull' : 'text-bear'}`}>₹{sig.target_price}</span></div>}
              {sig.stop_loss && <div><span className="text-[var(--text-muted)]">Risk</span><br /><span className={`font-mono ${sig.signal_type === 'BUY' ? 'text-bear' : 'text-bull'}`}>₹{sig.stop_loss}</span></div>}
              {sig.drawing?.distance_pct != null && <div><span className="text-[var(--text-muted)]">From Line</span><br /><span className="font-mono">{sig.drawing.distance_pct > 0 ? '+' : ''}{sig.drawing.distance_pct}%</span></div>}
              {sig.confirmations?.pivot && <div><span className="text-[var(--text-muted)]">Pivot</span><br /><span className="font-mono">₹{sig.confirmations.pivot}</span></div>}
              {sig.confirmations?.r1 && <div><span className="text-[var(--text-muted)]">R1</span><br /><span className="font-mono">₹{sig.confirmations.r1}</span></div>}
              {sig.confirmations?.r2 && <div><span className="text-[var(--text-muted)]">R2</span><br /><span className="font-mono">₹{sig.confirmations.r2}</span></div>}
              {sig.drawing?.type === 'harmonic' && sig.drawing.xb_ratio != null && (
                <>
                  <div><span className="text-[var(--text-muted)]">XB</span><br /><span className="font-mono">{sig.drawing.xb_ratio}</span></div>
                  <div><span className="text-[var(--text-muted)]">BC</span><br /><span className="font-mono">{sig.drawing.bc_ratio}</span></div>
                  <div><span className="text-[var(--text-muted)]">XD</span><br /><span className="font-mono">{sig.drawing.xd_ratio}</span></div>
                </>
              )}
              {sig.confidence != null && (
                <div>
                  <span className="text-[var(--text-muted)]">Score</span><br />
                  <span className="font-mono">{(sig.confidence * 100).toFixed(0)}%</span>
                  {confidenceSummary(sig.confirmations, sig.signal_type) && (
                    <button onClick={e => { e.stopPropagation(); setConfTip(confTip === i ? null : i) }}
                      className="ml-1 text-[var(--text-muted)] hover:text-[var(--text)] text-label">ⓘ</button>
                  )}
                </div>
              )}
              <div>
                <span className="text-[var(--text-muted)]">Detected</span><br />
                <span>{(() => {
                  const d = new Date(sig.detected_on)
                  const now = new Date(); now.setHours(0, 0, 0, 0)
                  const days = Math.round((now.getTime() - d.getTime()) / 86400000)
                  return days === 0 ? 'Today' : days === 1 ? 'Yesterday' : `${days}d ago`
                })()}</span>
              </div>
              {sig.confirmations?.stage2_weeks > 0 && (
                <div><span className="text-[var(--text-muted)]">Stage 2</span><br /><span className="font-mono">{sig.confirmations.stage2_weeks}w{sig.confirmations.stage2_since ? ` (since ${sig.confirmations.stage2_since})` : ''}</span></div>
              )}
              {confTip === i && confidenceSummary(sig.confirmations, sig.signal_type) && (
                <div className="col-span-2 sm:col-span-4 text-label text-[var(--text-muted)] bg-[var(--surface-light)] rounded px-2 py-1">
                  {confidenceSummary(sig.confirmations, sig.signal_type)}
                </div>
              )}
            </div>
          )}
        </div>
      ))}
    </div>
  )
}

export function FundamentalsPanel({ fund }: { fund: any }) {
  if (!fund) return null
  return (
    <details className="group">
      <summary className="flex items-center gap-3 px-4 py-2 cursor-pointer hover:bg-gray-50 dark:hover:bg-gray-800/50 text-title">
        {fund?.fundamental_score != null && fund.fundamental_score > 0 && (
          <span className={`px-1.5 py-0.5 rounded text-body font-bold ${
            fund.fundamental_score >= 4 ? 'bg-bull/20 text-bull' :
            fund.fundamental_score >= 2 ? 'bg-yellow-500/20 text-yellow-400' :
            'bg-[var(--surface-light)] text-[var(--text-muted)]'
          }`}>F{fund.fundamental_score}</span>
        )}
        <span className="text-[var(--text)] font-medium">Fundamentals</span>
        {fund?.pe_ratio && <span className="text-[var(--text-muted)] text-body ml-auto">PE {fund.pe_ratio}</span>}
        <span className="text-[var(--text-muted)] text-body group-open:rotate-180 transition">▼</span>
      </summary>
      <div className="px-4 py-2 bg-gray-50 dark:bg-gray-800/30 grid grid-cols-2 sm:grid-cols-4 gap-3 text-body">
        {fund?.market_cap && <div><span className="text-gray-500">Market Cap</span><br /><span className="font-mono">₹{(fund.market_cap / 10000000).toFixed(0)} Cr</span></div>}
        {fund?.pe_ratio && <div><span className="text-gray-500">PE Ratio</span><br /><span className="font-mono">{fund.pe_ratio}</span></div>}
        {fund?.sales_growth_ttm != null && <div><span className="text-gray-500">Sales Growth (TTM)</span><br /><span className={`font-mono ${fund.sales_growth_ttm > 0 ? 'text-bull' : 'text-bear'}`}>{fund.sales_growth_ttm}%</span></div>}
        {fund?.profit_growth_ttm != null && <div><span className="text-gray-500">Profit Growth (TTM)</span><br /><span className={`font-mono ${fund.profit_growth_ttm > 0 ? 'text-bull' : 'text-bear'}`}>{fund.profit_growth_ttm}%</span></div>}
        {fund?.opm_latest != null && <div><span className="text-gray-500">OPM</span><br /><span className="font-mono">{fund.opm_latest}% {fund.opm_expanding ? '↑' : ''}</span></div>}
        {fund?.roe_latest != null && <div><span className="text-gray-500">RoE</span><br /><span className="font-mono">{fund.roe_latest}% {fund.roe_improving ? '↑' : ''}</span></div>}
        {fund?.sales_growth_3y != null && <div><span className="text-gray-500">Sales Growth (3Y)</span><br /><span className="font-mono">{fund.sales_growth_3y}%</span></div>}
        {fund?.profit_growth_3y != null && <div><span className="text-gray-500">Profit Growth (3Y)</span><br /><span className="font-mono">{fund.profit_growth_3y}%</span></div>}
        {fund?.eps && <div><span className="text-gray-500">EPS</span><br /><span className="font-mono">₹{fund.eps}</span></div>}
        {fund?.sector && <div><span className="text-gray-500">Sector</span><br /><span>{fund.sector}</span></div>}
      </div>
    </details>
  )
}
