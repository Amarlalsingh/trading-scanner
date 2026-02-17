import { NextResponse } from 'next/server'

export async function GET(req: Request) {
  const { searchParams } = new URL(req.url)
  const symbols = searchParams.get('symbols')
  if (!symbols) return NextResponse.json({ error: 'symbols required' }, { status: 400 })

  try {
    const res = await fetch(
      `https://query1.finance.yahoo.com/v7/finance/quote?symbols=${symbols}`,
      { headers: { 'User-Agent': 'Mozilla/5.0' }, next: { revalidate: 60 } }
    )
    const data = await res.json()
    const quotes = (data?.quoteResponse?.result || []).map((q: any) => ({
      symbol: q.symbol?.replace('.NS', '').replace('.BO', ''),
      price: q.regularMarketPrice,
      change_pct: q.regularMarketChangePercent ? Math.round(q.regularMarketChangePercent * 100) / 100 : null,
      volume: q.regularMarketVolume,
      market_cap: q.marketCap || null,
      pe_ratio: q.trailingPE ? Math.round(q.trailingPE * 100) / 100 : null,
    }))
    return NextResponse.json(quotes)
  } catch {
    return NextResponse.json([], { status: 500 })
  }
}
