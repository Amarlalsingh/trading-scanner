// Shared UI constants — signal colors, pattern display names, status labels

export const SIGNAL_COLORS = {
  bull: 'bg-bull/15 text-bull',
  bear: 'bg-bear/15 text-bear',
  bullStrong: 'bg-bull/20 text-bull',
  bearStrong: 'bg-bear/20 text-bear',
} as const

export const STATUS_COLORS: Record<string, string> = {
  BREAKOUT: 'text-bull',
  RETEST:   'text-bull',
  WATCH:    'text-[var(--text-muted)]',
  BREAKDOWN:'text-bear',
}

export const STATUS_BORDER: Record<string, string> = {
  BREAKOUT: 'border-bull',
  RETEST:   'border-bull',
  WATCH:    'border-[var(--text-muted)]',
  BREAKDOWN:'border-bear',
}

// Short display names for pattern chips and stock cards
export const PATTERN_DISPLAY: Record<string, string> = {
  'Supertrend Crossover': 'Supertrend',
  'Bullish Engulfing':    'Engulfing ↑',
  'Bearish Engulfing':    'Engulfing ↓',
  'MACD Crossover':       'MACD Cross',
  'RSI Divergence':       'RSI Div',
  'Pivot R1 Breakout':    'Pivot R1',
  'Pivot R2 Breakout':    'Pivot R2',
}

export function patternDisplayName(pattern: string): string {
  const base = pattern.replace(' (W)', ' W')
  if (PATTERN_DISPLAY[base]) return PATTERN_DISPLAY[base]
  if (base.startsWith('Fibonacci')) return base.replace('Fibonacci ', 'Fib ').replace(' Bounce', '')
  return base
}

export function signalGrade(score: number): { label: string; color: string } {
  if (score >= 0.65) return { label: 'A', color: 'text-bull' }
  if (score >= 0.50) return { label: 'B', color: 'text-[var(--text)]' }
  if (score >= 0.35) return { label: 'C', color: 'text-[var(--text-muted)]' }
  return { label: 'D', color: 'text-[var(--text-muted)]' }
}
