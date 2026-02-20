'use client'
import { useEffect, useState } from 'react'
import { supabase } from '../lib/supabase'

export function AdminLink() {
  const [show, setShow] = useState(false)
  useEffect(() => {
    supabase.auth.getUser().then(({ data: { user } }) => {
      if (user?.email === process.env.NEXT_PUBLIC_ADMIN_EMAIL) setShow(true)
    })
  }, [])
  if (!show) return null
  return <a href="/admin" className="hover:text-[var(--text)] transition hidden sm:block">Admin</a>
}
