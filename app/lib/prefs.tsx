'use client'
import { createContext, useContext, useState, useEffect, ReactNode } from 'react'

interface Prefs {
  minMcap: number       // in crores, 0 = no filter
  setupDone: boolean    // has user seen the first-login popup
}

const defaults: Prefs = { minMcap: 1000, setupDone: false }

const PrefsContext = createContext<{
  prefs: Prefs
  update: (partial: Partial<Prefs>) => void
  showSetup: boolean
  dismissSetup: () => void
}>({ prefs: defaults, update: () => {}, showSetup: false, dismissSetup: () => {} })

export function PrefsProvider({ children }: { children: ReactNode }) {
  const [prefs, setPrefs] = useState<Prefs>(defaults)
  const [loaded, setLoaded] = useState(false)
  const [showSetup, setShowSetup] = useState(false)

  useEffect(() => {
    try {
      const stored = localStorage.getItem('scannerPrefs')
      if (stored) {
        setPrefs({ ...defaults, ...JSON.parse(stored) })
      } else {
        setShowSetup(true)
      }
    } catch {}
    setLoaded(true)
  }, [])

  const update = (partial: Partial<Prefs>) => {
    setPrefs(prev => {
      const next = { ...prev, ...partial }
      try { localStorage.setItem('scannerPrefs', JSON.stringify(next)) } catch {}
      return next
    })
  }

  const dismissSetup = () => {
    setShowSetup(false)
    update({ setupDone: true })
  }

  if (!loaded) return <>{children}</>
  return (
    <PrefsContext.Provider value={{ prefs, update, showSetup, dismissSetup }}>
      {children}
    </PrefsContext.Provider>
  )
}

export function usePrefs() { return useContext(PrefsContext) }
