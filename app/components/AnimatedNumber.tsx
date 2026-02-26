'use client'
import { useEffect, useRef, useState } from 'react'

/**
 * Animates a number from its previous value to the new value.
 * Flashes green/red briefly on change.
 */
export default function AnimatedNumber({
  value,
  format,
  className = '',
}: {
  value: number | null
  format: (n: number) => string
  className?: string
}) {
  const prev = useRef(value)
  const [display, setDisplay] = useState(value)
  const [flash, setFlash] = useState<'up' | 'down' | null>(null)
  const raf = useRef<number>(0)

  useEffect(() => {
    if (value == null || prev.current == null || value === prev.current) {
      prev.current = value
      setDisplay(value)
      return
    }

    const from = prev.current
    const to = value
    const dir = to > from ? 'up' : 'down'
    setFlash(dir)

    const start = performance.now()
    const duration = 400

    const tick = (now: number) => {
      const t = Math.min((now - start) / duration, 1)
      // ease-out cubic
      const ease = 1 - Math.pow(1 - t, 3)
      setDisplay(from + (to - from) * ease)
      if (t < 1) raf.current = requestAnimationFrame(tick)
    }
    raf.current = requestAnimationFrame(tick)
    prev.current = value

    const flashTimer = setTimeout(() => setFlash(null), 600)
    return () => {
      cancelAnimationFrame(raf.current)
      clearTimeout(flashTimer)
    }
  }, [value])

  if (display == null) return <span className={className}>—</span>

  return (
    <span
      className={`${className} transition-colors duration-500 ${
        flash === 'up' ? '!text-bull' : flash === 'down' ? '!text-bear' : ''
      }`}
    >
      {format(display)}
    </span>
  )
}
