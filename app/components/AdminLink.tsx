'use client'
import { useSession } from 'next-auth/react'

export function AdminLink() {
  const { data: session } = useSession()
  if (session?.user?.email !== process.env.NEXT_PUBLIC_ADMIN_EMAIL) return null
  return <a href="/admin" className="text-[10px] text-[var(--text-muted)] hover:text-[var(--text)] transition hidden sm:block">Admin</a>
}
