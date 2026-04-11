import { getServerSession } from 'next-auth'
import { NextResponse } from 'next/server'
import { authOptions } from '@/app/lib/auth'
import { createTelegramLinkToken } from '@/app/lib/alert-service'

export async function POST() {
  const session = await getServerSession(authOptions)
  const email = session?.user?.email?.trim().toLowerCase()
  if (!email) return NextResponse.json({ error: 'Unauthorized' }, { status: 401 })
  try {
    return NextResponse.json(await createTelegramLinkToken(email))
  } catch (error: any) {
    return NextResponse.json({ error: error.message || 'Failed to create Telegram link' }, { status: 502 })
  }
}
