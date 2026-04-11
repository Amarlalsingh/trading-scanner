import { getServerSession } from 'next-auth'
import { NextRequest, NextResponse } from 'next/server'
import { authOptions } from '@/app/lib/auth'
import { getUserAlerts, updateUserAlerts } from '@/app/lib/alert-service'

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
    return NextResponse.json(await getUserAlerts(email))
  } catch (error: any) {
    return NextResponse.json({ error: error.message || 'Failed to load alerts' }, { status: 502 })
  }
}

export async function PUT(request: NextRequest) {
  const email = await getUserEmail()
  if (!email) return NextResponse.json({ error: 'Unauthorized' }, { status: 401 })
  const body = await request.json().catch(() => ({}))
  try {
    return NextResponse.json(await updateUserAlerts(email, body))
  } catch (error: any) {
    return NextResponse.json({ error: error.message || 'Failed to update alerts' }, { status: 502 })
  }
}
