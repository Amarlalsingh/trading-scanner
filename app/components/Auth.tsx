'use client'

import { createContext, useContext, useEffect, useState } from 'react'
import { supabase } from '../lib/supabase'
import type { User } from '@supabase/supabase-js'

const AuthContext = createContext<{ user: User | null; loading: boolean }>({ user: null, loading: true })

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<User | null>(null)
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    supabase.auth.getSession().then(({ data }) => {
      setUser(data.session?.user ?? null)
      setLoading(false)
    })
    const { data: { subscription } } = supabase.auth.onAuthStateChange((_event, session) => {
      setUser(session?.user ?? null)
    })
    return () => subscription.unsubscribe()
  }, [])

  return <AuthContext.Provider value={{ user, loading }}>{children}</AuthContext.Provider>
}

export function useAuth() { return useContext(AuthContext) }

export function LoginButton() {
  const { user } = useAuth()

  const signIn = () => {
    supabase.auth.signInWithOAuth({
      provider: 'google',
      options: { redirectTo: window.location.origin }
    })
  }

  const signOut = () => supabase.auth.signOut()

  if (user) {
    const initial = (user.email?.[0] || '?').toUpperCase()
    return (
      <div className="flex items-center gap-1.5">
        <div className="w-6 h-6 rounded-full bg-accent/20 text-accent text-[10px] font-bold flex items-center justify-center" title={user.email || ''}>
          {initial}
        </div>
        <button onClick={signOut} className="text-[10px] text-[var(--text-muted)] hover:text-[var(--text)] transition">Logout</button>
      </div>
    )
  }

  return (
    <button onClick={signIn} className="text-[10px] px-2.5 py-1 rounded-lg bg-accent/15 text-accent hover:bg-accent/25 font-medium transition">
      Sign in
    </button>
  )
}
