import { NextRequest, NextResponse } from 'next/server'
import { PART_A_ENTRY_COOKIE, entryFor } from '@/lib/server/part-a-access'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

// Participant entry link. Entry 1 runs the ample-time situation first, entry 2 the restricted-time one first.
export function GET(
  req: NextRequest,
  { params }: { params: { token: string } },
) {
  const headers = {
    'Cache-Control': 'private, no-store',
    'Referrer-Policy': 'no-referrer',
    'X-Robots-Tag': 'noindex, nofollow',
  }
  if (!entryFor(params.token))
    return new NextResponse('链接无效，请使用研究者发给你的链接。', {
      status: 404,
      headers,
    })
  const origin = process.env.NEXTAUTH_URL
    ? new URL(process.env.NEXTAUTH_URL).origin
    : req.nextUrl.origin
  const response = NextResponse.redirect(new URL('/part-a/session', origin), {
    status: 303,
    headers,
  })
  response.cookies.set(PART_A_ENTRY_COOKIE, params.token, {
    httpOnly: true,
    secure: origin.startsWith('https://'),
    sameSite: 'lax',
    path: '/',
    maxAge: 14 * 24 * 60 * 60,
  })
  return response
}
