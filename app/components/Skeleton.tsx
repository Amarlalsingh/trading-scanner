export function Skeleton({ className = '' }: { className?: string }) {
  return <div className={`animate-pulse bg-[var(--surface-light)] rounded ${className}`} />
}

export function StockListSkeleton({ count = 8 }: { count?: number }) {
  return (
    <div className="space-y-1">
      {Array.from({ length: count }).map((_, i) => (
        <div key={i} className="flex items-center gap-3 px-3 py-3">
          <Skeleton className="w-16 h-4" />
          <div className="flex-1" />
          <Skeleton className="w-12 h-4" />
          <Skeleton className="w-8 h-3" />
        </div>
      ))}
    </div>
  )
}

export function CardSkeleton() {
  return (
    <div className="rounded-xl border border-[var(--border)] bg-[var(--surface)] p-4 space-y-3">
      <Skeleton className="w-24 h-4" />
      <Skeleton className="w-full h-2" />
      <Skeleton className="w-full h-2" />
      <Skeleton className="w-3/4 h-2" />
    </div>
  )
}
