import { NextResponse } from 'next/server'
import { PART_A_SESSION_COOKIE } from '@/lib/server/part-a-access'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

// Drops a participant session cookie whose session no longer exists (for example after the researcher
// cleared test data). The entry cookie stays, so the participant lands on the start page of their entry
// link instead of a dead-end error. A session that still exists is never affected: the page only calls
// this after the server answered that the session is gone.
export function POST() {
  const response = NextResponse.json(
    { ok: true },
    { headers: { 'Cache-Control': 'private, no-store' } },
  )
  response.cookies.set(PART_A_SESSION_COOKIE, '', { path: '/', maxAge: 0 })
  return response
}
