'use client'

import { useCallback, useEffect, useRef, useState } from 'react'
import { PlanTimeline, TimeItem, TimelineLegend } from './plan-timeline'
import { Lang, errorText, pick as choose, tr } from './i18n'

/** Minimum length of the reason for the chosen plan, not counting spaces. The server checks the same. */
const MIN_REASON = 10

type Rating = number | 'na'
type Ratings = Record<string, Record<string, Rating>>
type Evaluation = {
  status: 'draft' | 'submitted'
  step: number
  ratings: Ratings
  choice: string | null
  choice_dims: string[]
  choice_reason: string
  feedback: string
  submitted_at: string | null
}
type View = {
  run_id: string
  participant: string
  scenario_title: string
  timezone: string
  availability: TimeItem[]
  fixed_events: TimeItem[]
  tasks: {
    title: string
    deliverable: string
    minutes: number
    priority: string
    deadline_at: string
  }[]
  plans: { letter: string; blocks: TimeItem[]; breaks: TimeItem[] }[]
  evaluation: Evaluation
}

// Wording follows the evaluation plan, section 1.6. The English is a translation for English-speaking
// participants; the Chinese is the reference wording.
const TEXT = {
  zh: {
    instruction:
      '请结合给定的任务和时间条件，评价下面这份计划。这里没有标准答案，请按照你自己的工作习惯和安排偏好作答。',
    fit: ['完全不符合', '大部分不符合', '部分符合', '大部分符合', '完全符合'],
    exec: [
      '完全无法照着执行',
      '大部分无法照着执行',
      '部分可以照着执行',
      '大部分可以照着执行',
      '完全可以照着执行',
    ],
    overall: {
      fit: '总体而言，这份计划符合我希望采用的工作安排方式。',
      exec: '在给定的任务和时间条件下，我觉得自己能够照着这份计划执行。',
    },
    dims: {
      P1: [
        'P1 工作时段',
        '不同脑力投入的任务安排在一天的什么时段',
        '这份计划把不同脑力投入的任务安排在了通常适合我的时段。',
      ],
      P2: [
        'P2 任务顺序',
        '截止和重要性相近时，先做费脑的还是先做轻松的',
        '对于截止和重要性相近的任务，这份计划的先后顺序符合我的偏好。',
      ],
      P3: [
        'P3 工作块',
        '每次连续工作多长，以及长任务怎样分段或保持连续',
        '这份计划中，连续工作的时长和长任务的分段方式符合我的偏好。',
      ],
      P4: [
        'P4 休息安排',
        '是否明确排出休息，以及每次休息多长',
        '这份计划中，是否明确安排休息及其时长符合我的偏好。',
      ],
      P5: [
        'P5 集中或交替',
        '做完一块之后，继续推进同一项任务，还是换一项任务',
        '这份计划中，集中推进或交替推进不同任务的方式符合我的偏好。',
      ],
    } as Record<string, [string, string, string]>,
    other: '其他',
    none: '没有特别突出的因素',
  },
  en: {
    instruction:
      'Please rate the plan below, given the tasks and time conditions. There is no right answer; answer according to your own work habits and planning preferences.',
    fit: [
      'Does not fit at all',
      'Mostly does not fit',
      'Partly fits',
      'Mostly fits',
      'Fits completely',
    ],
    exec: [
      'Could not follow it at all',
      'Could mostly not follow it',
      'Could partly follow it',
      'Could mostly follow it',
      'Could follow it completely',
    ],
    overall: {
      fit: 'Overall, this plan fits the way I would like to arrange my work.',
      exec: 'Given these tasks and time conditions, I feel I could follow this plan.',
    },
    dims: {
      P1: [
        'P1 Time of day',
        'At what time of day tasks of different mental effort are placed',
        'This plan puts tasks of different mental effort at times of day that usually suit me.',
      ],
      P2: [
        'P2 Task order',
        'With similar deadlines and importance, whether demanding or lighter tasks come first',
        'For tasks with similar deadlines and importance, the order in this plan matches my preference.',
      ],
      P3: [
        'P3 Work blocks',
        'How long each stretch of work is, and how long tasks are split or kept together',
        'In this plan, the length of continuous work and the way long tasks are split match my preference.',
      ],
      P4: [
        'P4 Breaks',
        'Whether breaks are scheduled, and how long each break is',
        'In this plan, whether breaks are scheduled and how long they are matches my preference.',
      ],
      P5: [
        'P5 Focus or alternate',
        'After one block, whether to keep going on the same task or switch to another',
        'In this plan, the way it focuses on one task or alternates between tasks matches my preference.',
      ],
    } as Record<string, [string, string, string]>,
    other: 'Other',
    none: 'Nothing stood out',
  },
}
const DIM_KEYS = ['P1', 'P2', 'P3', 'P4', 'P5']
const ITEM_KEYS = ['fit', 'exec', 'P1', 'P2', 'P3', 'P4', 'P5']

const card = 'rounded-2xl border border-slate-200/80 bg-white p-6'
const primary =
  'rounded-lg bg-[#6E62C2] px-5 py-2.5 text-sm font-medium text-white hover:bg-[#6155B5] disabled:cursor-not-allowed disabled:opacity-40'
const ghost =
  'rounded-lg border border-slate-200 bg-white px-4 py-2 text-sm text-slate-600 hover:border-[#C9C2EC] disabled:opacity-40'
const textArea =
  'w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm text-slate-800 focus:border-[#B9B0E6] focus:outline-none focus:ring-2 focus:ring-[#E3DFF5]'
function pick(on: boolean) {
  return (
    'rounded-lg border px-3 py-2 text-left text-sm leading-5 transition-colors disabled:opacity-50 ' +
    (on
      ? 'border-[#9F94DE] bg-[#EEEBFA] font-medium text-[#4B4096]'
      : 'border-slate-200 bg-white text-slate-600 hover:border-[#D3CDEF]')
  )
}

async function call<T>(path: string, body?: object): Promise<T> {
  const r = await fetch('/api/part-a/' + path, {
    method: body ? 'POST' : 'GET',
    headers: { 'Content-Type': 'application/json' },
    body: body ? JSON.stringify(body) : undefined,
    cache: 'no-store',
  })
  const data = await r.json()
  if (!r.ok) throw new Error(data.message || `Request failed (${r.status})`)
  return data.data
}

function Scale({
  labels,
  value,
  disabled,
  onChange,
}: {
  labels: string[]
  value: Rating | undefined
  disabled: boolean
  onChange: (v: Rating) => void
}) {
  return (
    <div className="flex flex-wrap gap-2">
      {labels.map((label, i) => (
        <button
          key={i}
          type="button"
          disabled={disabled}
          aria-pressed={value === i + 1}
          className={pick(value === i + 1)}
          onClick={() => onChange(i + 1)}
        >
          <span className="mr-1 tabular-nums">{i + 1}</span>
          {label}
        </button>
      ))}
    </div>
  )
}

export function ParticipantEval({
  runId,
  endpoint,
  onSubmitted,
  lang = 'zh',
}: {
  lang?: Lang
  runId: string
  /** API path for start, save and submit. Participants use their own session route. */
  endpoint?: string
  onSubmitted?: () => void
}) {
  const path = endpoint || 'runs/' + runId + '/evaluation'
  const [view, setView] = useState<View | null>(null)
  const [ev, setEv] = useState<Evaluation | null>(null)
  const [error, setError] = useState('')
  const [saving, setSaving] = useState<'idle' | 'saving' | 'saved' | 'failed'>(
    'idle',
  )
  const [showTasks, setShowTasks] = useState(false)
  const [viewLetter, setViewLetter] = useState('A')
  const pending = useRef<Evaluation | null>(null)
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null)
  const locked = ev?.status === 'submitted'
  const L = choose(lang)
  const T = TEXT[lang]

  useEffect(() => {
    let stop = false
    call<View>(path, { action: 'start' })
      .then((v) => {
        if (stop) return
        setView(v)
        setEv(v.evaluation)
      })
      .catch((e) => setError(errorText(lang, (e as Error).message)))
    return () => {
      stop = true
    }
  }, [path, lang])

  const flush = useCallback(async () => {
    const draft = pending.current
    if (!draft) return
    pending.current = null
    setSaving('saving')
    try {
      await call(path, { action: 'save', ...draft })
      setSaving('saved')
    } catch (e) {
      pending.current = pending.current || draft
      setSaving('failed')
      setError(
        errorText(
          lang,
          '自动保存失败，请检查网络后继续：' + (e as Error).message,
        ),
      )
    }
  }, [path, lang])

  function change(patch: Partial<Evaluation>) {
    if (!ev || locked) return
    const next = { ...ev, ...patch }
    setEv(next)
    setError('')
    pending.current = next
    if (timer.current) clearTimeout(timer.current)
    timer.current = setTimeout(() => void flush(), 500)
  }
  async function goTo(step: number) {
    change({ step })
    if (timer.current) clearTimeout(timer.current)
    await flush()
    window.scrollTo({ top: 0 })
  }
  async function submit() {
    if (!ev) return
    if (timer.current) clearTimeout(timer.current)
    pending.current = null
    setSaving('saving')
    try {
      const v = await call<View>(path, {
        action: 'submit',
        ...ev,
      })
      // The server answers only after the submission is stored, so reaching here confirms it.
      setEv(v.evaluation)
      setSaving('saved')
      window.scrollTo({ top: 0 })
      if (v.evaluation.status === 'submitted') onSubmitted?.()
    } catch (e) {
      setSaving('failed')
      setError(errorText(lang, (e as Error).message))
    }
  }

  if (error && !view)
    return (
      <p className="rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-700">
        {error}
      </p>
    )
  if (!view || !ev)
    return (
      <p className="text-sm text-slate-500">
        {L('正在读取计划', 'Loading plans')}
      </p>
    )

  const taskOrder = view.tasks.map((t) => t.title)
  const rate = (letter: string, key: string, v: Rating) =>
    change({
      ratings: {
        ...ev.ratings,
        [letter]: { ...(ev.ratings[letter] || {}), [key]: v },
      },
    })
  // An old "cannot judge" answer in a draft counts as unanswered (the option was removed).
  const answered = (v: Rating | undefined) => v !== undefined && v !== 'na'
  const planDone = (letter: string) =>
    ITEM_KEYS.every((k) => answered(ev.ratings[letter]?.[k]))
  const status = (
    <span className="text-xs text-slate-400" role="status">
      {saving === 'saving'
        ? L('正在保存', 'Saving')
        : saving === 'saved'
          ? L('已自动保存', 'Saved')
          : saving === 'failed'
            ? L('保存失败', 'Save failed')
            : ''}
    </span>
  )
  const progress = (
    <div className="flex items-center gap-2 text-xs text-slate-500">
      {view.plans.map((p, i) => (
        <span
          key={p.letter}
          className={
            'rounded-full px-2.5 py-1 ' +
            (ev.step === i
              ? 'bg-[#F4F2FB] text-[#5B4FB0]'
              : planDone(p.letter)
                ? 'text-[#2F8784]'
                : '')
          }
        >
          {L('方案', 'Plan')} {p.letter}
          {planDone(p.letter) ? ' ✓' : ''}
        </span>
      ))}
      <span
        className={
          'rounded-full px-2.5 py-1 ' +
          (ev.step === 4 ? 'bg-[#F4F2FB] text-[#5B4FB0]' : '')
        }
      >
        {L('比较选择', 'Compare and choose')}
      </span>
    </div>
  )
  const taskPanel = (
    <div className="rounded-xl border border-slate-200 bg-slate-50/60 p-4 text-sm">
      <button
        type="button"
        className="text-slate-600 underline-offset-4 hover:underline"
        onClick={() => setShowTasks(!showTasks)}
      >
        {showTasks
          ? L('收起任务和时间条件', 'Hide tasks and time conditions')
          : L('查看任务和时间条件', 'Show tasks and time conditions')}
      </button>
      {showTasks && (
        <div className="mt-3 space-y-2">
          <p className="text-slate-500">
            {L('可用时间：', 'Available: ')}
            {view.availability
              .map(
                (w) => `${w.start_at.slice(11, 16)}–${w.end_at.slice(11, 16)}`,
              )
              .join(L('、', ', '))}
            {L('；', '; ')}
            {view.fixed_events
              .map(
                (e) =>
                  `${tr(lang, (e.title || '').replace(/，不可用$/, ''))} ${e.start_at.slice(11, 16)}–${e.end_at.slice(11, 16)}`,
              )
              .join(L('、', ', '))}
          </p>
          <ul className="space-y-1.5">
            {view.tasks.map((t) => (
              <li key={t.title}>
                <span className="font-medium">{tr(lang, t.title)}</span>
                <span className="ml-2 text-slate-500">
                  {L(
                    `${t.minutes} 分钟，优先级${t.priority}，${t.deadline_at.slice(11, 16)} 前完成`,
                    `${t.minutes} min, priority ${tr(lang, t.priority).toLowerCase()}, due by ${t.deadline_at.slice(11, 16)}`,
                  )}
                </span>
                <p className="text-xs text-slate-400">
                  {tr(lang, t.deliverable)}
                </p>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  )

  if (locked)
    return (
      <section className={card}>
        <h2 className="text-lg font-semibold">
          {L('评估已提交', 'Rating submitted')}
        </h2>
        <p className="mt-2 text-sm text-slate-600">
          {onSubmitted
            ? L('已保存。', 'Saved.')
            : '谢谢你的评价。请把电脑交回研究者。'}
        </p>
      </section>
    )

  if (ev.step <= 3) {
    const plan = view.plans[ev.step]
    const r = ev.ratings[plan.letter] || {}
    const overallDone = r.fit !== undefined && r.exec !== undefined
    return (
      <div className="space-y-5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          {progress}
          {status}
        </div>
        {error && (
          <p className="rounded-xl border border-red-200 bg-red-50 p-3 text-sm text-red-700">
            {error}
          </p>
        )}
        <div className="grid items-start gap-5 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.15fr)]">
          <section className={card + ' lg:sticky lg:top-4'}>
            <h2 className="text-lg font-semibold">
              {L('方案', 'Plan')} {plan.letter}
            </h2>
            <p className="mt-1 text-xs text-slate-400">
              {tr(lang, view.scenario_title)}
            </p>
            <div className="mt-3">
              <TimelineLegend taskOrder={taskOrder} lang={lang} />
            </div>
            <div className="mt-4">
              <PlanTimeline
                availability={view.availability}
                fixedEvents={view.fixed_events}
                blocks={plan.blocks}
                breaks={plan.breaks}
                taskOrder={taskOrder}
                lang={lang}
              />
            </div>
            <div className="mt-4">{taskPanel}</div>
          </section>
          <section className={card + ' space-y-7'}>
            <blockquote className="rounded-lg bg-slate-50 px-4 py-3 text-sm leading-6 text-slate-600">
              {T.instruction}
            </blockquote>
            {(['fit', 'exec'] as const).map((key, i) => (
              <div key={key} className="space-y-2.5">
                <p className="text-sm font-medium leading-6 text-slate-800">
                  {i + 1}. {T.overall[key]}
                </p>
                <Scale
                  labels={T[key]}
                  value={r[key]}
                  disabled={false}
                  onChange={(v) => rate(plan.letter, key, v)}
                />
              </div>
            ))}
            {overallDone ? (
              <>
                <div className="border-t border-slate-100 pt-5">
                  <p className="text-sm text-slate-500">
                    {L(
                      '下面五道题分别看计划的五个方面，请按这份计划在这一方面符合你习惯的程度打分。',
                      'The next five questions each look at one aspect of the plan. Please rate how well the plan fits your habits on that aspect.',
                    )}
                  </p>
                </div>
                {DIM_KEYS.map((key, i) => (
                  <div key={key} className="space-y-2.5">
                    <p className="text-xs text-slate-400">
                      {T.dims[key][0]}
                      {L('：', ': ')}
                      {T.dims[key][1]}
                    </p>
                    <p className="text-sm font-medium leading-6 text-slate-800">
                      {i + 3}. {T.dims[key][2]}
                    </p>
                    <Scale
                      labels={T.fit}
                      value={r[key]}
                      disabled={false}
                      onChange={(v) => rate(plan.letter, key, v)}
                    />
                  </div>
                ))}
              </>
            ) : (
              <p className="text-sm text-slate-400">
                {L(
                  '回答上面两道题后，会出现五道分项题。',
                  'Five more questions will appear after you answer the two above.',
                )}
              </p>
            )}
            <div className="flex justify-between border-t border-slate-100 pt-5">
              <button
                className={ghost}
                disabled={ev.step === 0}
                onClick={() => void goTo(ev.step - 1)}
              >
                {L('上一方案', 'Previous plan')}
              </button>
              <button
                className={primary}
                disabled={!planDone(plan.letter)}
                onClick={() => void goTo(ev.step + 1)}
              >
                {ev.step < 3
                  ? L('下一方案', 'Next plan')
                  : L('进入比较选择', 'Compare and choose')}
              </button>
            </div>
          </section>
        </div>
      </div>
    )
  }

  const reasonLength = ev.choice_reason.replace(/\s/g, '').length
  const canSubmit =
    view.plans.every((p) => planDone(p.letter)) &&
    ev.choice &&
    reasonLength >= MIN_REASON
  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        {progress}
        {status}
      </div>
      {error && (
        <p className="rounded-xl border border-red-200 bg-red-50 p-3 text-sm text-red-700">
          {error}
        </p>
      )}
      <div className="grid items-start gap-5 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.15fr)]">
        <section className={card + ' lg:sticky lg:top-4'}>
          <div className="flex flex-wrap items-center justify-between gap-3">
            <h2 className="text-lg font-semibold">
              {L('回看方案', 'Review the plans')}
            </h2>
            <div
              className="flex rounded-full border border-slate-200 p-0.5 text-sm"
              role="tablist"
              aria-label={L('切换方案', 'Switch plan')}
            >
              {view.plans.map((p) => (
                <button
                  key={p.letter}
                  type="button"
                  role="tab"
                  aria-selected={viewLetter === p.letter}
                  onClick={() => setViewLetter(p.letter)}
                  className={
                    'rounded-full px-3.5 py-1 ' +
                    (viewLetter === p.letter
                      ? 'bg-[#F4F2FB] font-medium text-[#5B4FB0]'
                      : 'text-slate-500')
                  }
                >
                  {L('方案', 'Plan')} {p.letter}
                </button>
              ))}
            </div>
          </div>
          {view.plans
            .filter((p) => p.letter === viewLetter)
            .map((p) => (
              <div key={p.letter} className="mt-4 space-y-4">
                <TimelineLegend taskOrder={taskOrder} lang={lang} />
                <PlanTimeline
                  availability={view.availability}
                  fixedEvents={view.fixed_events}
                  blocks={p.blocks}
                  breaks={p.breaks}
                  taskOrder={taskOrder}
                  lang={lang}
                />
              </div>
            ))}
          <div className="mt-4">{taskPanel}</div>
        </section>
        <section className={card + ' space-y-6'}>
          <div className="space-y-2.5">
            <p className="text-sm font-medium text-slate-800">
              {L(
                '四份方案中，你最愿意采用哪一份？',
                'Of the four plans, which one would you most like to use?',
              )}
            </p>
            <div className="flex flex-wrap gap-2">
              {view.plans.map((p) => (
                <button
                  key={p.letter}
                  type="button"
                  aria-pressed={ev.choice === p.letter}
                  className={pick(ev.choice === p.letter)}
                  onClick={() => change({ choice: p.letter })}
                >
                  {L('方案', 'Plan')} {p.letter}
                </button>
              ))}
              <button
                type="button"
                aria-pressed={ev.choice === 'none'}
                className={pick(ev.choice === 'none') + ' text-slate-500'}
                onClick={() => change({ choice: 'none' })}
              >
                {L('无明显偏好', 'No clear preference')}
              </button>
            </div>
          </div>
          <div className="space-y-2.5">
            <p className="text-sm font-medium text-slate-800">
              {L(
                '哪些安排最影响你的选择？最多选两项。',
                'Which aspects influenced your choice most? Choose up to two.',
              )}
            </p>
            <div className="flex flex-wrap gap-2">
              {[
                ...DIM_KEYS.map((k) => [k, T.dims[k][0]]),
                ['other', T.other],
                ['none', T.none],
              ].map(([key, label]) => {
                const on = ev.choice_dims.includes(key)
                return (
                  <button
                    key={key}
                    type="button"
                    aria-pressed={on}
                    disabled={!on && ev.choice_dims.length >= 2}
                    className={pick(on)}
                    onClick={() =>
                      change({
                        choice_dims: on
                          ? ev.choice_dims.filter((d) => d !== key)
                          : [...ev.choice_dims, key],
                      })
                    }
                  >
                    {label}
                  </button>
                )
              })}
            </div>
          </div>
          <label className="block space-y-2">
            <span className="text-sm font-medium text-slate-800">
              {L(
                '请结合计划里的具体安排说明原因（必填，至少 10 个字）',
                'Please explain why, referring to specific parts of the plans (required, at least 10 characters)',
              )}
            </span>
            <textarea
              className={textArea}
              rows={3}
              value={ev.choice_reason}
              onChange={(e) => change({ choice_reason: e.target.value })}
            />
            {reasonLength < MIN_REASON && (
              <span className="block text-xs text-slate-500">
                {L(
                  `已写 ${reasonLength} 个字，还需 ${MIN_REASON - reasonLength} 个字`,
                  `${reasonLength} characters so far, ${MIN_REASON - reasonLength} more needed`,
                )}
              </span>
            )}
          </label>
          <label className="block space-y-2">
            <span className="text-sm font-medium text-slate-800">
              {L(
                '如果可以修改，你最想改哪份方案的哪处安排？（选填）',
                'If you could change something, which part of which plan would you change most? (optional)',
              )}
            </span>
            <textarea
              className={textArea}
              rows={3}
              value={ev.feedback}
              onChange={(e) => change({ feedback: e.target.value })}
            />
          </label>
          <div className="flex justify-between border-t border-slate-100 pt-5">
            <button className={ghost} onClick={() => void goTo(3)}>
              {L('回到方案 D', 'Back to plan D')}
            </button>
            <button
              className={primary}
              disabled={!canSubmit || saving === 'saving'}
              onClick={() => void submit()}
            >
              {L('提交评估', 'Submit')}
            </button>
          </div>
        </section>
      </div>
    </div>
  )
}
