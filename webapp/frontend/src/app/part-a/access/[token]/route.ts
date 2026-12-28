import { NextResponse } from 'next/server'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

// Researcher links are switched off for the remote study; no researcher cookie is issued any more.
export function GET() {
  return new NextResponse('此链接已停用。', {
    status: 404,
    headers: {
      'Cache-Control': 'private, no-store',
      'Referrer-Policy': 'no-referrer',
      'X-Robots-Tag': 'noindex, nofollow',
    },
  })
}
