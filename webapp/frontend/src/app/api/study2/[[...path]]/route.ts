import { createHash, createHmac } from 'node:crypto'
import { getHumanOSUserId } from '@/lib/server/humanos-user'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

async function proxy(
  req: Request,
  { params }: { params: { path?: string[] } },
) {
  const fail = (message: string, status: number) =>
    Response.json({ error: { message } }, { status })
  if (process.env.HUMANOS_STUDY2_ENABLED !== '1')
    return fail('研究二未启用', 404)
  const segments = params.path || []
  const event = segments.join('/') === 'feishu/events' && req.method === 'POST'
  const actor = event ? null : await getHumanOSUserId()
  if (!event && !actor) return fail('请登录后继续', 401)
  const secret = process.env.HUMANOS_STUDY2_PROXY_SECRET || ''
  if (!event && secret.length < 32) return fail('研究二代理尚未配置', 503)
  const body = req.method === 'GET' ? '' : await req.text()
  if (Buffer.byteLength(body) > 512000) return fail('请求过大', 413)
  if (!event && body) {
    try {
      const parsed = JSON.parse(body)
      if (!parsed || Array.isArray(parsed) || typeof parsed !== 'object')
        throw Error()
    } catch {
      return fail('请求必须是 JSON 对象', 422)
    }
  }
  const path =
    '/api/study2/' +
    segments.map(encodeURIComponent).join('/') +
    new URL(req.url).search
  const headers: Record<string, string> = { 'Content-Type': 'application/json' }
  if (event) {
    for (const key of [
      'X-Lark-Request-Timestamp',
      'X-Lark-Request-Nonce',
      'X-Lark-Signature',
    ])
      headers[key] = req.headers.get(key) || ''
  } else {
    const timestamp = String(Math.floor(Date.now() / 1000))
    headers['X-Study2-Actor'] = actor!
    headers['X-Study2-Time'] = timestamp
    headers['X-Study2-Signature'] = createHmac('sha256', secret)
      .update(
        [
          timestamp,
          actor!,
          req.method,
          path,
          createHash('sha256').update(body).digest('hex'),
        ].join('\n'),
      )
      .digest('hex')
  }
  try {
    const response = await fetch(
      (process.env.HUMANOS_BACKEND_URL || 'http://localhost:8787').replace(
        /\/$/,
        '',
      ) + path,
      {
        method: req.method,
        body: req.method === 'GET' ? undefined : body,
        headers,
        cache: 'no-store',
        signal: AbortSignal.timeout(20000),
      },
    )
    if (
      response.ok &&
      /^researcher\/export-archive(\/(main|supplement))?$/.test(
        segments.join('/'),
      )
    ) {
      return new Response(await response.arrayBuffer(), {
        status: 200,
        headers: {
          'Content-Type': 'application/zip',
          'Cache-Control': 'no-store',
          'Content-Disposition':
            'attachment; filename="humanos-study2-' +
            (segments[2] || 'export') +
            '.zip"',
        },
      })
    }
    return Response.json(await response.json(), { status: response.status })
  } catch {
    return fail('研究二后端暂不可用，请刷新核对保存状态后再重试', 502)
  }
}

export const GET = proxy
export const POST = proxy
export const PUT = proxy
