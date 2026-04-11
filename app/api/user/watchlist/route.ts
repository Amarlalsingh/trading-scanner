import { getServerSession } from 'next-auth'
import { NextRequest, NextResponse } from 'next/server'
import { authOptions } from '@/app/lib/auth'
import { addUserWatchlistSymbol, deleteUserWatchlistSymbol, getUserWatchlist } from '@/app/lib/alert-service'

async function getUserEmail() {
  const session = await getServerSession(authOptions)
  const email = session?.user?.email?.trim().toLowerCase()
  if (!email) return null
  return email
}

export async function GET() {
  const email = await getUserEmail()
  if (!email) return NextResponse.json({ error: 'Unauthorized' }, { status: 401 })
  try {
    const data = await getUserWatchlist(email)
    return NextResponse.json(data)
  } catch (error: any) {
    return NextResponse.json({ error: error.message || 'Failed to load watchlist' }, { status: 502 })
  }
}

export async function POST(request: NextRequest) {
  const email = await getUserEmail()
  if (!email) return NextResponse.json({ error: 'Unauthorized' }, { status: 401 })
  const body = await request.json().catch(() => ({}))
  const symbol = String(body.symbol || '').trim().toUpperCase()
  if (!symbol) return NextResponse.json({ error: 'Missing symbol' }, { status: 400 })
  try {
    const data = await addUserWatchlistSymbol(email, symbol)
    return NextResponse.json(data)
  } catch (error: any) {
    return NextResponse.json({ error: error.message || 'Failed to add symbol' }, { status: 502 })
  }
}

export async function DELETE(request: NextRequest) {
  const email = await getUserEmail()
  if (!email) return NextResponse.json({ error: 'Unauthorized' }, { status: 401 })
  const symbol = request.nextUrl.searchParams.get('symbol')?.trim().toUpperCase()
  if (!symbol) return NextResponse.json({ error: 'Missing symbol' }, { status: 400 })
  try {
    const data = await deleteUserWatchlistSymbol(email, symbol)
    return NextResponse.json(data)
  } catch (error: any) {
    return NextResponse.json({ error: error.message || 'Failed to remove symbol' }, { status: 502 })
  }
}
