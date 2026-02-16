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
    return (
      <div className="flex items-center gap-2">
        <span className="text-xs text-[var(--text-muted)] hidden sm:inline">{user.email}</span>
        <button onClick={signOut} className="text-xs text-[var(--text-muted)] hover:text-[var(--text)] transition">Logout</button>
      </div>
    )
  }

  return (
    <button onClick={signIn} className="text-xs px-2 py-1 rounded bg-blue-600 text-white hover:bg-blue-700 transition">
      Sign in
    </button>
  )
}
