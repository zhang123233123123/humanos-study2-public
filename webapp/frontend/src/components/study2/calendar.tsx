import { DateTime } from 'luxon'
import { useEffect, useState } from 'react'
import type { Day, PlanOutput, Node } from './types'

const ms = Date.parse
function time(value: number, day: Day) {
  return DateTime.fromMillis(value, { zone: day.timezone }).toFormat('HH:mm')
}
function title(day: Day, id: string) {
  return day.setup?.tasks.find((t) => t.id === id)?.title || '任务'
}
function useNow() {
  const [now, set] = useState(Date.now)
  useEffect(() => {
    const timer = setInterval(() => set(Date.now()), 15000)
    return () => clearInterval(timer)
  }, [])
  return now
}

export function Timeline({
  day,
  plan,
  actual = false,
  open,
  peer,
}: {
  day: Day
  plan: PlanOutput
  actual?: boolean
  open?: (id: string) => void
  peer?: PlanOutput
}) {
  const now = useNow()
  const events = [
    ...(actual
      ? day.nodes.filter((n) =>
          ['reported', 'pending', 'unanswered'].includes(n.status),
        )
      : plan.blocks
    ).map((b) => {
      const n = 'status' in b ? (b as Node) : undefined
      const changed =
        peer &&
        !peer.blocks.some(
          (x) =>
            x.task_id === b.task_id &&
            ms(x.start_at) === ms(b.start_at) &&
            ms(x.end_at) === ms(b.end_at),
        )
      return {
        ...b,
        kind: n?.status === 'reported' ? 'reported' : 'work',
        label: title(day, b.task_id),
        note:
          n?.progress_status === 'completed'
            ? '✓ 已完成这段'
            : n?.progress_status === 'paused'
              ? '已暂停'
              : n?.status === 'reported'
                ? '已上报'
                : n?.status === 'unanswered'
                  ? '未上报'
                  : changed
                    ? '安排有变化'
                    : '',
        node: n?.status === 'pending' ? n.id : '',
      }
    }),
    ...(plan.breaks || []).map((b) => ({
      ...b,
      kind: 'break',
      label: '休息',
      note: '',
      node: '',
    })),
    ...(day.setup?.fixed_events || []).map((b) => ({
      ...b,
      kind: 'fixed',
      label: b.title || '固定事项',
      note: '固定',
      node: '',
    })),
  ]
    .filter((x) => ms(x.end_at) > ms(x.start_at))
    .sort((a, b) => ms(a.start_at) - ms(b.start_at))
  if (!events.length) return <p>暂无安排</p>
  const intervals = [
    ...events,
    ...(peer?.blocks || []),
    ...(peer?.breaks || []),
  ]
  const start =
    Math.floor(Math.min(...intervals.map((x) => ms(x.start_at))) / 3600000) *
    3600000
  const end = Math.max(...intervals.map((x) => ms(x.end_at)))
  const points = [
    ...new Set([
      start,
      ...intervals.flatMap((x) => [ms(x.start_at), ms(x.end_at)]),
    ]),
  ]
    .filter(Number.isFinite)
    .sort((a, b) => a - b)
  const offsets = [0]
  for (let i = 1; i < points.length; i++) {
    const a = points[i - 1],
      b = points[i]
    const duration = (b - a) / 60000
    offsets.push(
      offsets[i - 1] +
        (intervals.some((x) => ms(x.start_at) <= a && ms(x.end_at) >= b)
          ? Math.max(72, duration * 1.5)
          : Math.min(84, Math.max(20, duration))),
    )
  }
  function y(t: number) {
    const i = points.findIndex((v) => v >= t)
    if (i <= 0) return 0
    return (
      offsets[i - 1] +
      ((offsets[i] - offsets[i - 1]) * (t - points[i - 1])) /
        (points[i] - points[i - 1])
    )
  }
  return (
    <div
      className="s2-axis"
      style={{ height: y(end) + 32 }}
      aria-label="单日时间轴"
    >
      {events.map((x, i) => {
        const a = ms(x.start_at),
          b = ms(x.end_at)
        const overlaps = events.some(
          (v, j) => i !== j && ms(v.start_at) < b && ms(v.end_at) > a,
        )
        const inner = (
          <>
            <strong>{x.label}</strong>
            <small>
              {time(a, day)}–{time(b, day)}　{x.note}
            </small>
          </>
        )
        return (
          <div
            key={i}
            className="s2-slot"
            style={{ top: y(a), height: y(b) - y(a) - 4 }}
          >
            <time>{time(a, day)}</time>
            {x.node && open && a <= now ? (
              <button
                className={'s2-block ' + x.kind}
                onClick={() => open(x.node)}
              >
                {inner}
              </button>
            ) : (
              <div className={'s2-block ' + x.kind}>{inner}</div>
            )}
            {overlaps && <span className="s2-overlap">时段重叠</span>}
          </div>
        )
      })}
      <time style={{ top: y(end) }}>{time(end, day)}</time>
      {actual && now >= start && now < end && (
        <div className="s2-now" style={{ top: y(now) }}>
          <span>{time(now, day)}</span>
        </div>
      )}
    </div>
  )
}

export function Calendar({
  day,
  plan,
  busy,
  open,
  go,
  edit,
  act,
}: {
  day: Day
  plan: PlanOutput
  busy: boolean
  open: (id: string) => void
  go: (tab: string) => void
  edit: (add: boolean) => void
  act: (action: string) => void
}) {
  const now = useNow()
  const pending = day.nodes
    .filter((n) => n.status === 'pending')
    .sort((a, b) => ms(a.start_at) - ms(b.start_at))
  const current = pending.find(
    (n) => ms(n.start_at) <= now && ms(n.end_at) > now,
  )
  const due = pending.filter((n) => ms(n.end_at) <= now)
  const focus = current || due[0] || pending[0]
  const closed = day.status === 'closed'
  return (
    <div className="s2-board">
      <section id="s2-tasks" className="s2-card">
        <h2>今日任务</h2>
        {day.setup?.tasks.map((t) => (
          <div className="s2-task" key={t.id}>
            <strong>{t.title}</strong>
            <small>
              {!t.remaining_minutes
                ? '✓ 已完成'
                : t.target_minutes
                  ? '今天还需 ' + t.target_minutes + ' 分钟'
                  : '今天无剩余安排'}
            </small>
          </div>
        ))}
        {!closed && (
          <>
            <button disabled={busy} onClick={() => edit(true)}>
              ＋ 添加任务
            </button>
            <button disabled={busy} onClick={() => edit(false)}>
              编辑任务与可用时间
            </button>
          </>
        )}
      </section>
      <section id="s2-today" className="s2-card">
        <h2>{closed ? '当天记录' : '今日安排'}</h2>
        <p className="s2-muted">
          {day.date} · {day.timezone}
        </p>
        <Timeline
          day={day}
          plan={plan}
          actual
          open={closed || busy ? undefined : open}
        />
      </section>
      {!closed && (
        <aside className="s2-card s2-current">
          <h2>{current ? '当前任务' : due.length ? '待更新' : '接下来'}</h2>
          {focus ? (
            <>
              <strong>{title(day, focus.task_id)}</strong>
              <p>
                {time(ms(focus.start_at), day)}–{time(ms(focus.end_at), day)}
              </p>
              <button
                className="primary"
                disabled={busy || ms(focus.start_at) > now}
                onClick={() => open(focus.id)}
              >
                {ms(focus.start_at) > now ? '尚未开始' : '更新进度'}
              </button>
            </>
          ) : (
            <p>没有待更新的任务段。</p>
          )}
          {due
            .filter((n) => n !== focus)
            .map((n) => (
              <button key={n.id} disabled={busy} onClick={() => open(n.id)}>
                补报 {time(ms(n.start_at), day)} · {title(day, n.task_id)}
              </button>
            ))}
          <hr />
          {day.can_report_state !== false && (
            <button disabled={busy} onClick={() => go('state')}>
              更新状态
            </button>
          )}
          <button disabled={busy} onClick={() => act('edit-plan')}>
            调整计划
          </button>
          <button disabled={busy} onClick={() => act('suggestion')}>
            请求一份调整建议
          </button>
          <button disabled={busy} onClick={() => go('review')}>
            每日回顾
          </button>
        </aside>
      )}
      {!closed && (
        <div className="s2-dock">
          <a href="#s2-today">今日计划</a>
          <a href="#s2-tasks">任务</a>
          {day.can_report_state !== false && (
            <button disabled={busy} onClick={() => go('state')}>
              更新状态
            </button>
          )}
          <a href="#s2-more">更多</a>
        </div>
      )}
    </div>
  )
}
