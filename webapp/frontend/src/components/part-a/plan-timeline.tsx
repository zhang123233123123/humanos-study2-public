'use client'

/**
 * Single-day calendar in the style of Google Calendar's day view. Every block sits at its real start
 * time and its height is exactly proportional to its length; nothing is padded or spaced out, so blocks
 * that touch in time also touch on screen. All plans of a scenario share the same time range and scale.
 */
import { Lang, pick, tr } from './i18n'

export type TimeItem = {
  start_at: string
  end_at: string
  title?: string
  minutes?: number
}

function minuteOf(iso: string) {
  return Number(iso.slice(11, 13)) * 60 + Number(iso.slice(14, 16))
}
function hm(m: number) {
  return `${String(Math.floor(m / 60)).padStart(2, '0')}:${String(m % 60).padStart(2, '0')}`
}

// One colour per task, assigned by the task's position in the scenario, so a task keeps its colour in
// every plan. Breaks use teal with stripes and fixed events grey, which no task colour resembles.
const TASK_COLORS = [
  { bg: '#ECE9FA', bar: '#8378D0' },
  { bg: '#E5EEFA', bar: '#5F8FD0' },
  { bg: '#FBEFDF', bar: '#D19A4E' },
  { bg: '#FAE8EF', bar: '#C9739A' },
  { bg: '#EEF1E1', bar: '#97A55A' },
  { bg: '#F0E9F5', bar: '#A27BBF' },
]
export function taskColor(index: number) {
  return TASK_COLORS[
    ((index % TASK_COLORS.length) + TASK_COLORS.length) % TASK_COLORS.length
  ]
}

type Ev = {
  start: number
  end: number
  kind: 'work' | 'break' | 'fixed'
  title: string
  color?: { bg: string; bar: string }
}

export function PlanTimeline({
  availability,
  fixedEvents,
  blocks,
  breaks,
  taskOrder,
  pxPerMinute = 1.4,
  lang = 'zh',
}: {
  lang?: Lang
  availability: TimeItem[]
  fixedEvents: TimeItem[]
  blocks: TimeItem[]
  breaks: TimeItem[]
  /** Task titles in scenario order; decides each task's colour. */
  taskOrder: string[]
  pxPerMinute?: number
}) {
  const L = pick(lang)
  const windows = availability.map(
    (w) => [minuteOf(w.start_at), minuteOf(w.end_at)] as const,
  )
  // The visible range comes from the scenario's windows only, never from a plan's own end time:
  // from the first window's whole hour to the exact end of the last window (09:00 to 21:30 in the study).
  const dayStart = Math.floor(Math.min(...windows.map((w) => w[0])) / 60) * 60
  const dayEnd = Math.max(...windows.map((w) => w[1]))
  const y = (m: number) => (m - dayStart) * pxPerMinute
  const hours: number[] = []
  for (let h = dayStart; h <= dayEnd; h += 60) hours.push(h)
  const off: [number, number][] = []
  let cursor = dayStart
  for (const [a, b] of [...windows].sort((p, q) => p[0] - q[0])) {
    if (a > cursor) off.push([cursor, a])
    cursor = Math.max(cursor, b)
  }
  if (cursor < dayEnd) off.push([cursor, dayEnd])

  const events: Ev[] = [
    ...fixedEvents.map((e) => ({
      start: minuteOf(e.start_at),
      end: minuteOf(e.end_at),
      kind: 'fixed' as const,
      title: tr(lang, (e.title || '固定事项').replace(/，不可用$/, '')),
    })),
    ...blocks.map((b) => ({
      start: minuteOf(b.start_at),
      end: minuteOf(b.end_at),
      kind: 'work' as const,
      title: tr(lang, b.title || ''),
      color: taskColor(taskOrder.indexOf(b.title || '')),
    })),
    ...breaks.map((b) => ({
      start: minuteOf(b.start_at),
      end: minuteOf(b.end_at),
      kind: 'break' as const,
      title: L('休息', 'Break'),
    })),
  ].sort((a, b) => a.start - b.start)

  // Unscheduled stretches inside available time, labelled faintly when long enough to read.
  const busy = events.map((e) => [e.start, e.end] as const)
  const free: [number, number][] = []
  for (const [a, b] of windows) {
    let t = a
    for (const [s, e] of busy
      .filter(([s, e]) => e > a && s < b)
      .sort((p, q) => p[0] - q[0])) {
      if (s > t) free.push([t, s])
      t = Math.max(t, e)
    }
    if (t < b) free.push([t, b])
  }

  return (
    <div className="relative select-none" style={{ height: y(dayEnd) + 8 }}>
      {hours.map((h) => (
        <div
          key={h}
          className="absolute left-0 right-0 flex items-center"
          style={{ top: y(h) - 7 }}
        >
          <span className="w-12 shrink-0 pr-2 text-right text-[11px] leading-[14px] tabular-nums text-slate-400">
            {hm(h)}
          </span>
          <span className="h-px flex-1 bg-slate-200" />
        </div>
      ))}
      <div
        className="absolute left-12 right-0 top-0"
        style={{ height: y(dayEnd) }}
      >
        {off.map(([a, b], i) => (
          <div
            key={'off' + i}
            className="absolute left-0 right-0"
            style={{
              top: y(a),
              height: y(b) - y(a),
              background:
                'repeating-linear-gradient(135deg,#EEF0F3 0 5px,#F8F9FB 5px 10px)',
            }}
            title={L('不可用', 'Unavailable')}
          />
        ))}
        {free.map(([a, b], i) =>
          b - a >= 30 ? (
            <div
              key={'free' + i}
              className="absolute left-2 text-[11px] text-slate-300"
              style={{ top: y(a) + 4 }}
            >
              {L('未安排', 'Unscheduled')} {hm(a)}–{hm(b)}
            </div>
          ) : null,
        )}
        {events.map((e, i) => {
          const top = y(e.start)
          const h = y(e.end) - top
          const prev = events[i - 1]
          const continues =
            !!prev &&
            prev.kind === 'work' &&
            e.kind === 'work' &&
            prev.end === e.start &&
            prev.title === e.title
          const oneLine = h < 48
          // Very short blocks (a 5-minute break is 7 px tall) keep their true height; the label floats as
          // a small tag on top instead of being squeezed inside.
          const tiny = h < 18
          const bg =
            e.kind === 'work'
              ? e.color!.bg
              : e.kind === 'break'
                ? '#E3F2F1'
                : '#EEF0F3'
          const bar =
            e.kind === 'work'
              ? e.color!.bar
              : e.kind === 'break'
                ? '#4FA6A1'
                : '#B8BEC8'
          return (
            <div
              key={i}
              className={`absolute left-0 right-1 px-2 ${tiny ? 'z-10 overflow-visible' : 'overflow-hidden'} ${oneLine ? 'flex items-center gap-2' : 'pt-1'}`}
              style={{
                top,
                height: h,
                background:
                  e.kind === 'break'
                    ? `repeating-linear-gradient(135deg,${bg} 0 6px,#F1F9F8 6px 12px)`
                    : bg,
                borderLeft: `3px solid ${bar}`,
                // A hairline marks where one block ends and the next begins. A continuation of the same
                // task gets a dashed line instead, so it does not read as a pause between the two parts.
                borderTop:
                  prev && prev.end === e.start
                    ? `1px ${continues ? 'dashed' : 'solid'} rgba(255,255,255,0.95)`
                    : undefined,
                boxShadow:
                  prev && prev.end === e.start && !continues
                    ? 'inset 0 1px 0 rgba(15,23,42,0.08)'
                    : undefined,
              }}
              title={`${hm(e.start)}–${hm(e.end)} ${e.title}`}
            >
              {tiny ? (
                <span className="absolute right-2 top-1/2 z-10 -translate-y-1/2 whitespace-nowrap rounded bg-white/95 px-1.5 text-[10px] leading-[14px] text-slate-600 shadow-sm">
                  {e.title}
                  {continues ? L('（续）', ' (cont.)') : ''} {hm(e.start)}–
                  {hm(e.end)}
                  {L('，', ', ')}
                  {e.end - e.start} {L('分钟', 'min')}
                </span>
              ) : (
                <>
                  <span
                    className={`truncate text-[13px] leading-tight ${e.kind === 'work' ? 'font-medium text-slate-800' : e.kind === 'break' ? 'text-[#2F7A77]' : 'text-slate-500'}`}
                  >
                    {e.title}
                    {continues ? L('（续）', ' (cont.)') : ''}
                  </span>
                  <span
                    className={`shrink-0 text-[11px] leading-tight tabular-nums text-slate-500 ${oneLine ? '' : 'mt-0.5 block'}`}
                  >
                    {hm(e.start)}–{hm(e.end)}
                    {L('，', ', ')}
                    {e.end - e.start} {L('分钟', 'min')}
                  </span>
                </>
              )}
            </div>
          )
        })}
      </div>
    </div>
  )
}

export function TimelineLegend({
  taskOrder,
  lang = 'zh',
}: {
  taskOrder: string[]
  lang?: Lang
}) {
  const L = pick(lang)
  return (
    <div className="flex flex-wrap gap-x-4 gap-y-1.5 text-xs text-slate-500">
      {taskOrder.map((t, i) => (
        <span key={t} className="flex items-center gap-1.5">
          <span
            className="h-3 w-3 rounded-sm"
            style={{
              background: taskColor(i).bg,
              borderLeft: `3px solid ${taskColor(i).bar}`,
            }}
          />
          {tr(lang, t)}
        </span>
      ))}
      <span className="flex items-center gap-1.5">
        <span
          className="h-3 w-3 rounded-sm"
          style={{
            background:
              'repeating-linear-gradient(135deg,#E3F2F1 0 3px,#F1F9F8 3px 6px)',
            borderLeft: '3px solid #4FA6A1',
          }}
        />
        {L('休息', 'Break')}
      </span>
      <span className="flex items-center gap-1.5">
        <span
          className="h-3 w-3 rounded-sm"
          style={{ background: '#EEF0F3', borderLeft: '3px solid #B8BEC8' }}
        />
        {L('已有其他安排', 'Other commitments')}
      </span>
      <span className="flex items-center gap-1.5">
        <span className="h-3 w-3 rounded-sm border border-dashed border-slate-300 bg-white" />
        {L('未安排', 'Unscheduled')}
      </span>
      <span className="flex items-center gap-1.5">
        <span
          className="h-3 w-3 rounded-sm"
          style={{
            background:
              'repeating-linear-gradient(135deg,#EEF0F3 0 3px,#F8F9FB 3px 6px)',
          }}
        />
        {L('不可用', 'Unavailable')}
      </span>
    </div>
  )
}
