'use client'
import { useState, useRef, ReactNode } from 'react'

export function Tip({ text, children }: { text: string; children: ReactNode }) {
  const [show, setShow] = useState(false)
  const timeout = useRef<any>(null)

  return (
    <span className="relative inline-flex"
      onMouseEnter={() => { clearTimeout(timeout.current); timeout.current = setTimeout(() => setShow(true), 300) }}
      onMouseLeave={() => { clearTimeout(timeout.current); setShow(false) }}
      onTouchStart={() => setShow(v => !v)}>
      {children}
      {show && (
        <span className="absolute bottom-full left-1/2 -translate-x-1/2 mb-1.5 px-2 py-1 rounded-lg bg-[var(--text)] text-[var(--bg)] text-[10px] leading-tight whitespace-nowrap z-50 pointer-events-none animate-in fade-in duration-150">
          {text}
        </span>
      )}
    </span>
  )
}
