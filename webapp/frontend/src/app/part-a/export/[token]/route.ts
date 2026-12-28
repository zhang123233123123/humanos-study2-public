import { createHash, createHmac, timingSafeEqual } from 'node:crypto'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

// Researcher-only download of all study data (database copy and md records) as one zip.
// The link's token is checked against HUMANOS_PARTA_EXPORT_HASH; the token itself is never stored.
const headers = {
  'Cache-Control': 'private, no-store',
  'Referrer-Policy': 'no-referrer',
  'X-Robots-Tag': 'noindex, nofollow',
}

function validToken(token: string) {
  const expected = process.env.HUMANOS_PARTA_EXPORT_HASH || ''
  if (
    !/^[a-f0-9]{64}$/.test(expected) ||
    !/^[A-Za-z0-9_-]{43,128}$/.test(token)
  )
    return false
  return timingSafeEqual(
    createHash('sha256').update(token).digest(),
    Buffer.from(expected, 'hex'),
  )
}

export async function GET(
  _req: Request,
  { params }: { params: { token: string } },
) {
  if (process.env.HUMANOS_PARTA_MODE !== '1' || !validToken(params.token))
    return new Response('链接无效。', { status: 404, headers })
  const secret = process.env.HUMANOS_PARTA_PROXY_SECRET || ''
  if (secret.length < 32)
    return new Response('代理尚未配置。', { status: 503, headers })
  const path = '/api/part-a/export'
  const actor = 'parta_export'
  const timestamp = String(Math.floor(Date.now() / 1000))
  const digest = createHash('sha256').update('').digest('hex')
  const signature = createHmac('sha256', secret)
    .update([timestamp, actor, 'GET', path, digest].join('\n'))
    .digest('hex')
  try {
    const result = await fetch(
      (process.env.HUMANOS_BACKEND_URL || 'http://localhost:8787').replace(
        /\/$/,
        '',
      ) + path,
      {
        cache: 'no-store',
        signal: AbortSignal.timeout(60000),
        headers: {
          'X-Simulation-Actor': actor,
          'X-Simulation-Time': timestamp,
          'X-Simulation-Signature': signature,
        },
      },
    )
    const data = await result.json()
    if (!result.ok)
      return new Response(data?.message || '导出失败。', {
        status: result.status,
        headers,
      })
    const { filename, zip_base64 } = data.data
    return new Response(Buffer.from(zip_base64, 'base64'), {
      headers: {
        ...headers,
        'Content-Type': 'application/zip',
        'Content-Disposition': `attachment; filename="${filename}"`,
      },
    })
  } catch {
    return new Response('后端暂时不可用。', { status: 502, headers })
  }
}
