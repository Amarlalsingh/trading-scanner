'use client'

import { createContext, useContext } from 'react'
import { useSession, signIn, signOut } from 'next-auth/react'
import { ProfileMenu } from './Preferences'

interface AuthContextType { user: { email?: string | null; name?: string | null } | null; loading: boolean }
const AuthContext = createContext<AuthContextType>({ user: null, loading: true })

export function AuthProvider({ children }: { children: React.ReactNode }) {
  // NextAuth handles session via SessionProvider — AuthProvider is now a passthrough
  return <>{children}</>
}

export function useAuth() {
  const { data: session, status } = useSession()
  return {
    user: session?.user ?? null,
    loading: status === 'loading',
  }
}

export function LoginButton() {
  const { data: session, status } = useSession()

  if (status === 'loading') return null

  if (session?.user) {
    return <ProfileMenu user={session.user as any} onSignOut={() => signOut()} />
  }

  return (
    <button
      onClick={() => signIn('google', { callbackUrl: window.location.href }, { prompt: 'select_account' })}
      className="text-[10px] px-2.5 py-1 rounded-lg bg-accent/15 text-accent hover:bg-accent/25 font-medium transition">
      Sign in
    </button>
  )
}
