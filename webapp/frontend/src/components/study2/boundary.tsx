'use client'

import { ReactNode } from 'react'
import { usePathname } from 'next/navigation'

// Study 2 owns its workflow. Never mount legacy workspace polling or global state dialogs here.
export function Study2Boundary({
  children,
  standard,
}: {
  children: ReactNode
  standard: ReactNode
}) {
  const path = usePathname()
  return path === '/app/study2' || path.startsWith('/app/study2/') ? (
    <>{children}</>
  ) : (
    <>{standard}</>
  )
}
