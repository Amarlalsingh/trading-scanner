'use client'
import { useParams, redirect } from 'next/navigation'
export default function StockDetail() {
  const { symbol } = useParams()
  redirect(`/scan?symbol=${symbol}`)
}
