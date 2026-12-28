import { createHash, createHmac } from 'node:crypto'
import {
  PART_A_SESSION_COOKIE,
  getPartAActor,
  getParticipantActor,
} from '@/lib/server/part-a-access'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

async function proxy(
  req: Request,
  { params }: { params: { path?: string[] } },
) {
  if (process.env.HUMANOS_PARTA_MODE !== '1')
    return Response.json({ message: 'Part A模式未启用' }, { status: 404 })
  // Participant paths use only the participant identity; everything else needs a researcher link.
  const participantPath = (params.path || [])[0] === 'participant'
  const actor = participantPath ? getParticipantActor() : getPartAActor()
  if (!actor)
    return Response.json(
      {
        message: participantPath
          ? '请使用研究者发给你的链接进入。'
          : '请通过专属访问链接进入 Part A。',
      },
      { status: 401 },
    )
  if (req.method !== 'GET') {
    const origin = new URL(process.env.NEXTAUTH_URL || req.url).origin
    if (req.headers.get('origin') !== origin)
      return Response.json({ message: '请求来源无效。' }, { status: 403 })
  }
  const secret = process.env.HUMANOS_PARTA_PROXY_SECRET || ''
  if (secret.length < 32)
    return Response.json({ message: 'Part A代理尚未配置' }, { status: 503 })
  const body = req.method === 'GET' ? '' : await req.text()
  if (Buffer.byteLength(body) > 512000)
    return Response.json({ message: '请求过大' }, { status: 413 })
  const path =
    '/api/part-a/' +
    (params.path || []).map(encodeURIComponent).join('/') +
    new URL(req.url).search
  const timestamp = String(Math.floor(Date.now() / 1000))
  const digest = createHash('sha256').update(body).digest('hex')
  const signature = createHmac('sha256', secret)
    .update([timestamp, actor, req.method, path, digest].join('\n'))
    .digest('hex')
  try {
    const result = await fetch(
      (process.env.HUMANOS_BACKEND_URL || 'http://localhost:8787').replace(
        /\/$/,
        '',
      ) + path,
      {
        method: req.method,
        body: req.method === 'GET' ? undefined : body,
        cache: 'no-store',
        signal: AbortSignal.timeout(20000),
        headers: {
          'Content-Type': 'application/json',
          'X-Simulation-Actor': actor,
          'X-Simulation-Time': timestamp,
          'X-Simulation-Signature': signature,
        },
      },
    )
    const data = await result.json()
    const headers = new Headers({ 'Cache-Control': 'private, no-store' })
    // The new session token goes only into an httpOnly cookie; the page never sees it.
    const token = data?.data?.session_token
    if (participantPath && typeof token === 'string') {
      delete data.data.session_token
      const secure = (process.env.NEXTAUTH_URL || req.url).startsWith(
        'https://',
      )
      headers.append(
        'Set-Cookie',
        `${PART_A_SESSION_COOKIE}=${token}; Path=/; HttpOnly; SameSite=Lax; Max-Age=${14 * 24 * 60 * 60}${secure ? '; Secure' : ''}`,
      )
    }
    return Response.json(data, { status: result.status, headers })
  } catch {
    return Response.json(
      { message: 'Part A后端暂时不可用，请刷新查看保存状态后重试。' },
      { status: 502 },
    )
  }
}
export const GET = proxy
export const POST = proxy
