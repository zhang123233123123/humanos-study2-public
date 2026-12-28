'use client'

import { useCallback, useEffect, useState } from 'react'

/**
 * Researcher console for the remote sessions. Every action names the session by its own ID, so two researchers
 * hosting at the same time never write into each other's records. Interview notes are written per round in the
 * run view (onOpenRun), which saves them on that round's own record.
 */

type RoundSummary = {
  scenario_id: string
  run_id: string | null
  skipped: null | { by: string; at: string }
  run_status?: string
  evaluation_status?: string | null
}
type Session = {
  id: string
  pid: string
  entry: string
  order: string[]
  created_at: string
  updated_at?: string
  consent: { done?: boolean; by?: string; at?: string; note?: string }
  host: null | { name: string; at: string }
  stage: string
  rounds: RoundSummary[]
  ended: null | { by: string; at: string }
  profile_started_at?: string
  profile_submitted_at?: string
}

const card = 'rounded-2xl border border-slate-200/80 bg-white p-5'
const ghostButton =
  'rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-sm text-slate-600 hover:border-[#C9C2EC] hover:text-[#5B4FB0] disabled:cursor-not-allowed disabled:opacity-40'
const primaryButton =
  'rounded-lg bg-[#6E62C2] px-3.5 py-1.5 text-sm font-medium text-white hover:bg-[#6155B5] disabled:cursor-not-allowed disabled:opacity-40'
const inputClass =
  'w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm text-slate-800 focus:border-[#B9B0E6] focus:outline-none focus:ring-2 focus:ring-[#E3DFF5]'
const SCENARIO: Record<string, string> = {
  'S1-L': 'S1 宽松',
  'S1-T': 'S1 紧张',
}

async function api<T>(path: string, body?: object): Promise<T> {
  const response = await fetch('/api/part-a/' + path, {
    method: body ? 'POST' : 'GET',
    headers: { 'Content-Type': 'application/json' },
    body: body ? JSON.stringify(body) : undefined,
    cache: 'no-store',
  })
  const data = await response.json().catch(() => ({}))
  if (!response.ok)
    throw new Error(data.message || `请求失败（${response.status}）`)
  return data.data
}
function time(value?: string) {
  if (!value) return ''
  const d = new Date(value)
  return Number.isNaN(d.getTime())
    ? value
    : d.toLocaleString('zh-CN', { hour12: false })
}
function roundText(r: RoundSummary) {
  if (r.skipped) return '已跳过（生成失败）'
  if (!r.run_id) return '未开始'
  if (r.run_status === 'completed_with_errors') return '生成失败'
  if (r.run_status === 'running' || r.run_status === 'queued') return '正在生成'
  if (r.evaluation_status === 'submitted') return '已提交'
  if (r.evaluation_status === 'draft') return '评估中'
  return '已生成'
}

export function SessionsConsole({
  onOpenRun,
}: {
  onOpenRun: (runId: string) => void
}) {
  const [me, setMe] = useState('')
  const [list, setList] = useState<Session[]>([])
  const [selected, setSelected] = useState<string | null>(null)
  const [mine, setMine] = useState(false)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [consentNote, setConsentNote] = useState('')
  const [confirmEnd, setConfirmEnd] = useState(false)

  const refresh = useCallback(async () => {
    try {
      setList(await api<Session[]>('sessions'))
      setError('')
    } catch (e) {
      setError((e as Error).message)
    }
  }, [])
  useEffect(() => {
    void api<{ name: string }>('whoami')
      .then((r) => setMe(r.name))
      .catch(() => undefined)
    void refresh()
    const t = setInterval(() => void refresh(), 5000)
    return () => clearInterval(t)
  }, [refresh])
  useEffect(() => {
    setConsentNote('')
    setConfirmEnd(false)
  }, [selected])

  async function act(path: string, body: object = {}) {
    if (!selected) return
    setBusy(true)
    setError('')
    try {
      const updated = await api<Session>(`sessions/${selected}/${path}`, body)
      setList((cur) => cur.map((s) => (s.id === updated.id ? updated : s)))
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  const shown = mine ? list.filter((s) => s.host?.name === me) : list
  const s = list.find((x) => x.id === selected) || null

  return (
    <div className="space-y-4">
      {error && (
        <p
          role="alert"
          className="rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700"
        >
          {error}
        </p>
      )}
      <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.1fr)]">
        <section className={card}>
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="text-base font-semibold">参与者会话</h2>
              <p className="mt-0.5 text-xs text-slate-400">
                {me ? `你是 ${me}，` : ''}每 5 秒自动刷新
              </p>
            </div>
            <label className="flex items-center gap-2 text-xs text-slate-500">
              <input
                type="checkbox"
                className="accent-[#6E62C2]"
                checked={mine}
                onChange={(e) => setMine(e.target.checked)}
              />
              只看我主持的
            </label>
          </div>
          {shown.length === 0 ? (
            <p className="mt-6 text-sm text-slate-400">
              还没有参与者开始。参与者打开入口链接并填写编号后会出现在这里。
            </p>
          ) : (
            <div className="mt-4 overflow-x-auto">
              <table className="w-full min-w-[460px] text-left text-sm">
                <thead className="text-xs text-slate-400">
                  <tr>
                    <th className="py-2 font-medium">编号</th>
                    <th className="py-2 font-medium">入口</th>
                    <th className="py-2 font-medium">知情同意</th>
                    <th className="py-2 font-medium">进度</th>
                    <th className="py-2 font-medium">主持</th>
                  </tr>
                </thead>
                <tbody>
                  {shown.map((x) => (
                    <tr
                      key={x.id}
                      onClick={() => setSelected(x.id)}
                      className={
                        'cursor-pointer border-t border-slate-100 ' +
                        (x.id === selected
                          ? 'bg-[#F4F2FB]'
                          : 'hover:bg-slate-50')
                      }
                    >
                      <td className="py-2.5 pl-1 font-medium">{x.pid}</td>
                      <td className="py-2.5 text-slate-500">{x.entry}</td>
                      <td className="py-2.5">
                        {x.consent.done ? (
                          <span className="text-[#2F8784]">已完成</span>
                        ) : (
                          <span className="text-amber-600">未记录</span>
                        )}
                      </td>
                      <td
                        className={
                          'py-2.5 ' +
                          (x.stage.includes('失败')
                            ? 'text-red-600'
                            : 'text-slate-600')
                        }
                      >
                        {x.stage}
                      </td>
                      <td className="py-2.5 text-slate-500">
                        {x.host?.name || '—'}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>

        <section className={card}>
          {!s ? (
            <p className="text-sm text-slate-400">在左边选一位参与者。</p>
          ) : (
            <div className="space-y-5">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <h3 className="text-lg font-semibold">{s.pid}</h3>
                  <p className="mt-0.5 text-xs text-slate-400">
                    入口 {s.entry}：
                    {s.order.map((o) => SCENARIO[o] || o).join(' → ')}
                    　会话 {s.id.slice(0, 8)}
                  </p>
                </div>
                {s.host?.name === me ? (
                  <span className="rounded-full bg-[#EEEBFA] px-3 py-1 text-xs text-[#4B4096]">
                    由你主持
                  </span>
                ) : (
                  <button
                    className={primaryButton}
                    disabled={busy || !!s.ended}
                    onClick={() => void act('claim')}
                  >
                    {s.host
                      ? `改为我主持（现在是 ${s.host.name}）`
                      : '我来主持'}
                  </button>
                )}
              </div>

              <div className="rounded-xl bg-slate-50 px-4 py-3 text-sm">
                <p className="font-medium text-slate-700">知情同意</p>
                {s.consent.done ? (
                  <p className="mt-1 text-slate-600">
                    已完成，{s.consent.by} 记录于 {time(s.consent.at)}
                    {s.consent.note ? `。备注：${s.consent.note}` : ''}
                  </p>
                ) : (
                  <div className="mt-2 space-y-2">
                    <p className="text-xs leading-5 text-slate-500">
                      按批准的知情同意材料完成后再记录。记录之前，参与者页面停在等待页，不收集任何回答。
                    </p>
                    <input
                      className={inputClass}
                      placeholder="备注（可选），例如 外部表单已提交"
                      maxLength={500}
                      value={consentNote}
                      onChange={(e) => setConsentNote(e.target.value)}
                    />
                    <button
                      className={primaryButton}
                      disabled={busy || !!s.ended}
                      onClick={() =>
                        void act('consent', { done: true, note: consentNote })
                      }
                    >
                      记录知情同意已完成
                    </button>
                  </div>
                )}
              </div>

              <div className="text-sm">
                <p className="font-medium text-slate-700">进度：{s.stage}</p>
                <p className="mt-1 text-xs text-slate-400">
                  开始于 {time(s.created_at)}
                  {s.profile_started_at &&
                    `　Profile 开始 ${time(s.profile_started_at)}`}
                  {s.profile_submitted_at &&
                    `　完成 ${time(s.profile_submitted_at)}`}
                </p>
              </div>

              <ul className="space-y-2">
                {s.rounds.map((r, i) => (
                  <li
                    key={i}
                    className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-100 px-4 py-3 text-sm"
                  >
                    <div>
                      <p className="font-medium">
                        第 {i + 1} 轮　
                        {SCENARIO[r.scenario_id] || r.scenario_id}
                      </p>
                      <p
                        className={
                          'mt-0.5 text-xs ' +
                          (r.run_status === 'completed_with_errors' &&
                          !r.skipped
                            ? 'text-red-600'
                            : 'text-slate-500')
                        }
                      >
                        {roundText(r)}
                      </p>
                    </div>
                    <div className="flex flex-wrap gap-2">
                      {r.run_status === 'completed_with_errors' &&
                        !r.skipped &&
                        !s.ended && (
                          <button
                            className={ghostButton}
                            disabled={busy}
                            onClick={() => void act('skip', { round: i })}
                          >
                            向参与者说明后，跳过这一轮
                          </button>
                        )}
                      {r.run_id && (
                        <button
                          className={ghostButton}
                          onClick={() => onOpenRun(r.run_id as string)}
                        >
                          查看结果与访谈记录
                        </button>
                      )}
                    </div>
                  </li>
                ))}
              </ul>

              {!s.ended ? (
                <div className="border-t border-slate-100 pt-4">
                  {!confirmEnd ? (
                    <button
                      className={ghostButton}
                      onClick={() => setConfirmEnd(true)}
                    >
                      结束这位参与者的实验
                    </button>
                  ) : (
                    <div className="flex flex-wrap items-center gap-2 text-sm">
                      <span className="text-slate-600">
                        结束后参与者页面不能再继续。确定吗？
                      </span>
                      <button
                        className={primaryButton}
                        disabled={busy}
                        onClick={() => void act('end')}
                      >
                        确定结束
                      </button>
                      <button
                        className={ghostButton}
                        onClick={() => setConfirmEnd(false)}
                      >
                        取消
                      </button>
                    </div>
                  )}
                </div>
              ) : (
                <p className="border-t border-slate-100 pt-4 text-sm text-slate-500">
                  已由 {s.ended.by} 于 {time(s.ended.at)} 结束。
                </p>
              )}
            </div>
          )}
        </section>
      </div>
    </div>
  )
}
