'use client'

import { useCallback, useEffect, useState } from 'react'
import { ParticipantEval } from './participant-eval'
import { Lang, errorText, pick, rememberLang, storedLang, tr } from './i18n'

/**
 * Participant-only flow for the remote one-to-one sessions. It talks only to /api/part-a/participant/*,
 * which accepts nothing but this participant's own session, and it has no researcher controls.
 * Order: introduction, participant number, background, effort ratings,
 * Profile, then round 1 and round 2, each with its own time conditions, plans and evaluation.
 */

type Question = {
  id: string
  text: string
  multi: boolean
  options: { value: string; label: string }[]
}
type Group = { dimension: string; name: string; questions: Question[] }
type Answer = {
  status: 'explicit' | 'task_dependent' | 'no_preference'
  value?: string | string[]
  note?: string
  custom_minutes?: number
}
type Background = {
  stage: string
  major: string
  frequency: string
  methods: string[]
}
type Round = {
  index: number
  available_windows: { start: string; end: string }[]
  fixed: { label: string; start: string; end: string }[]
  tasks: {
    task_id: string
    title: string
    minutes: number
    priority: string
    earliest_start: string
    deadline: string
  }[]
  skipped: boolean
  run: null | 'generating' | 'ready' | 'failed'
  evaluation: null | 'draft' | 'submitted'
  check: { options: string[]; passed: boolean }
}
type State = {
  pid: string
  background: Background | null
  efforts: Record<string, number> | null
  profile: {
    answers: Record<string, Answer>
    confirmed: boolean
    submitted_at: string | null
  }
  tasks: {
    task_id: string
    title: string
    deliverable: string
    minutes: number
    priority: string
  }[]
  questionnaire: Group[]
  rounds: Round[]
  transition_seen: boolean
  ended: boolean
  lang?: Lang
}

const EMPTY_BG: Background = {
  stage: '',
  major: '',
  frequency: '',
  methods: [],
}
const BG_STAGES = ['本科生', '硕士研究生', '博士研究生', '其他']
const BG_FREQ = ['从不', '很少', '有时', '经常', '几乎每天']
const BG_METHODS = ['脑中安排', '纸笔', '待办清单', '日历', 'AI 工具', '其他']
const BG_NONE = '不做计划'
const effortLabels = {
  zh: ['很少', '比较少', '一般', '比较多', '很多'],
  en: ['Very little', 'Little', 'Moderate', 'Much', 'Very much'],
}
const card = 'rounded-2xl border border-slate-200/80 bg-white p-6'
const inputClass =
  'w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm text-slate-800 focus:border-[#B9B0E6] focus:outline-none focus:ring-2 focus:ring-[#E3DFF5] disabled:opacity-50'
const ghostButton =
  'rounded-lg border border-slate-200 bg-white px-4 py-2 text-sm text-slate-600 hover:border-[#C9C2EC] hover:text-[#5B4FB0] disabled:cursor-not-allowed disabled:opacity-40'
const primaryButton =
  'rounded-lg bg-[#6E62C2] px-5 py-2.5 text-sm font-medium text-white hover:bg-[#6155B5] disabled:cursor-not-allowed disabled:opacity-40'
const text = 'text-[15px] leading-7 text-slate-600'
function option(on: boolean) {
  return (
    'rounded-lg border px-3.5 py-2 text-left text-sm transition-colors disabled:opacity-50 ' +
    (on
      ? 'border-[#9F94DE] bg-[#EEEBFA] font-medium text-[#4B4096]'
      : 'border-slate-200 bg-white text-slate-600 hover:border-[#D3CDEF]')
  )
}
function textOption(on: boolean) {
  return (
    'text-xs underline-offset-4 disabled:opacity-50 ' +
    (on
      ? 'font-medium text-[#2F8784] underline'
      : 'text-slate-400 hover:text-slate-600')
  )
}
class ApiError extends Error {
  status: number
  constructor(message: string, status: number) {
    super(message)
    this.status = status
  }
}
async function api<T>(path: string, body?: object): Promise<T> {
  const response = await fetch('/api/part-a/participant/' + path, {
    method: body ? 'POST' : 'GET',
    headers: { 'Content-Type': 'application/json' },
    body: body ? JSON.stringify(body) : undefined,
    cache: 'no-store',
  })
  const data = await response.json().catch(() => ({}))
  if (!response.ok)
    throw new ApiError(
      data.message || `Request failed (${response.status})`,
      response.status,
    )
  return data.data
}
const bgComplete = (b: Background) =>
  !!b.stage && !!b.major.trim() && !!b.frequency && b.methods.length > 0
const roundDone = (r: Round) => r.skipped || r.evaluation === 'submitted'
const ROUND_NAMES = { zh: ['第一轮', '第二轮'], en: ['Round 1', 'Round 2'] }

export default function ParticipantApp() {
  const [state, setState] = useState<State | null>(null)
  const [noSession, setNoSession] = useState(false)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [introDone, setIntroDone] = useState(false)
  const [pid, setPid] = useState('')
  const [background, setBackground] = useState<Background>(EMPTY_BG)
  const [efforts, setEfforts] = useState<Record<string, number>>({})
  const [answers, setAnswers] = useState<Record<string, Answer>>({})
  const [confirmed, setConfirmed] = useState(false)
  const [dim, setDim] = useState(0)
  const [queued, setQueued] = useState(false)
  const [checkPick, setCheckPick] = useState('')
  const [checkWrong, setCheckWrong] = useState(false)
  const [lang, setLang] = useState<Lang>('zh')
  const L = pick(lang)
  const fail = (e: unknown) =>
    setError(
      errorText(
        lang,
        (e as Error).message,
        e instanceof ApiError ? e.status : undefined,
      ),
    )
  useEffect(() => setLang(storedLang()), [])
  function chooseLang(next: Lang) {
    setLang(next)
    rememberLang(next)
    setError('')
    if (state) void api<State>('save', { lang: next }).catch(() => undefined)
  }

  const apply = useCallback((s: State) => {
    setState(s)
    setNoSession(false)
    if (s.lang) setLang(s.lang)
  }, [])
  const refresh = useCallback(async () => {
    try {
      try {
        apply(await api<State>('state'))
      } catch (e) {
        // The browser still holds a session cookie for a session that no longer exists (for example after
        // test data was cleared). Drop that cookie once and try again, so the entry link shows its start page.
        if (!(e instanceof ApiError && e.status === 404)) throw e
        await fetch('/part-a/reset', { method: 'POST', cache: 'no-store' })
        apply(await api<State>('state'))
      }
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) setNoSession(true)
      else
        setError(
          errorText(
            storedLang(),
            (e as Error).message,
            e instanceof ApiError ? e.status : undefined,
          ),
        )
    } finally {
      setLoading(false)
    }
  }, [apply])
  useEffect(() => {
    void refresh()
  }, [refresh])
  // Seed the forms from the server once, so a refresh or another browser tab continues where it was.
  useEffect(() => {
    if (!state) return
    if (state.background) setBackground(state.background)
    if (state.efforts) setEfforts(state.efforts)
    setAnswers((a) => (Object.keys(a).length ? a : state.profile.answers || {}))
    setConfirmed((c) => c || state.profile.confirmed)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [state?.pid])

  const current = state ? currentRound(state) : null
  useEffect(() => {
    setCheckPick('')
    setCheckWrong(false)
  }, [current])
  const waiting =
    !!state &&
    !state.ended &&
    current !== null &&
    state.rounds[current].run === 'generating'
  useEffect(() => {
    if (!waiting) return
    const t = setInterval(() => void refresh(), 3000)
    return () => clearInterval(t)
  }, [waiting, refresh])

  async function save(body: object) {
    setBusy(true)
    setError('')
    try {
      apply(await api<State>('save', body))
      window.scrollTo({ top: 0 })
      return true
    } catch (e) {
      fail(e)
      return false
    } finally {
      setBusy(false)
    }
  }
  async function answerCheck(i: number, answer: string) {
    setBusy(true)
    setError('')
    setCheckPick(answer)
    try {
      const r = await api<{ correct: boolean; state: State }>(
        `rounds/${i}/check`,
        { answer },
      )
      setCheckWrong(!r.correct)
      apply(r.state)
    } catch (e) {
      fail(e)
    } finally {
      setBusy(false)
    }
  }
  async function continueFailed(i: number) {
    setBusy(true)
    setError('')
    try {
      apply(await api<State>(`rounds/${i}/continue`, {}))
      window.scrollTo({ top: 0 })
    } catch (e) {
      fail(e)
    } finally {
      setBusy(false)
    }
  }
  async function start() {
    setBusy(true)
    setError('')
    try {
      const r = await api<{ state: State }>('start', { pid, lang })
      apply(r.state)
    } catch (e) {
      fail(e)
    } finally {
      setBusy(false)
    }
  }
  async function generate(i: number) {
    setBusy(true)
    setError('')
    for (;;) {
      try {
        apply(await api<State>(`rounds/${i}/generate`, {}))
        setQueued(false)
        break
      } catch (e) {
        // Another session is generating: wait in line instead of failing.
        if (e instanceof ApiError && e.status === 429) {
          setQueued(true)
          await new Promise((r) => setTimeout(r, 5000))
          continue
        }
        setQueued(false)
        fail(e)
        break
      }
    }
    setBusy(false)
  }

  const shell = (body: React.ReactNode, step?: string, langSwitch = false) => (
    <div className="min-h-screen bg-[#F8F8FB] text-slate-800">
      <header className="border-b border-slate-200/70 bg-white">
        <div className="mx-auto flex max-w-4xl items-center justify-between px-4 py-4">
          <p className="text-base font-semibold">
            HumanOS{' '}
            <span className="font-normal text-slate-400">
              {L('研究', 'Study')}
            </span>
          </p>
          {langSwitch ? (
            <div
              className="flex rounded-full border border-slate-200 p-0.5 text-xs"
              role="group"
              aria-label="Language"
            >
              {(['zh', 'en'] as Lang[]).map((l) => (
                <button
                  key={l}
                  type="button"
                  aria-pressed={lang === l}
                  onClick={() => chooseLang(l)}
                  className={
                    'rounded-full px-3 py-1 ' +
                    (lang === l
                      ? 'bg-[#EEEBFA] font-medium text-[#4B4096]'
                      : 'text-slate-500')
                  }
                >
                  {l === 'zh' ? '中文' : 'English'}
                </button>
              ))}
            </div>
          ) : (
            <span className="text-xs text-slate-400">
              {state
                ? L(`参与者 ${state.pid}`, `Participant ${state.pid}`)
                : ''}
              {step ? `　${step}` : ''}
            </span>
          )}
        </div>
      </header>
      <main className="mx-auto max-w-4xl space-y-4 px-4 py-8">
        {error && (
          <p
            className="rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700"
            role="alert"
          >
            {error}
          </p>
        )}
        {body}
      </main>
    </div>
  )

  if (loading)
    return shell(
      <p className="text-sm text-slate-500">{L('正在加载', 'Loading')}</p>,
    )

  if (noSession && !introDone)
    return shell(
      <section className={card + ' mx-auto max-w-2xl space-y-5'}>
        <h2 className="text-xl font-semibold leading-snug">
          {L(
            '如果这就是你的一天，你会怎样安排？',
            'If this were your day, how would you plan it?',
          )}
        </h2>
        <p className={text}>
          {L(
            '我们想了解，不同的学习计划是否符合人们各自的工作习惯。',
            'We want to learn whether different study plans fit the way different people like to work.',
          )}
        </p>
        <p className={text}>
          {lang === 'en' ? (
            <>
              Please imagine that today you need to finish the assignments and
              review for a course you know well. All materials are ready, and{' '}
              <strong className="rounded bg-amber-100 px-1 font-medium text-slate-900">
                the tasks are independent of each other; no task has to be done
                before another.
              </strong>{' '}
              Each estimated time already includes preparing, checking and
              revising, so no extra time is needed. The tasks, priorities and
              deadline are set by the study.
            </>
          ) : (
            <>
              接下来，请你想象：今天需要完成一门熟悉课程的作业与复习。相关材料均已准备好，
              <strong className="rounded bg-amber-100 px-1 font-medium text-slate-900">
                各项任务相互独立，没有前后依赖。
              </strong>
              每项预计用时已包含内部的准备、检查与修改，不需要额外增加时间。任务、优先级和截止时间由研究设定。
            </>
          )}
        </p>
        <p className={text}>
          {L(
            '你将体验两个情境：任务完全相同，只是可用时间不同，一个较多，一个较少。请分别代入，只考虑页面给出的时间条件，不需要加入自己的真实日程。',
            'You will go through two situations with exactly the same tasks; only the available time differs, more in one and less in the other. In each, imagine yourself in that day and consider only the time conditions shown on the page, not your own real schedule.',
          )}
        </p>
        <div className={text}>
          <p>{L('你需要：', 'You will:')}</p>
          <ul className="mt-1 list-disc space-y-1 pl-5">
            <li>
              {L(
                '根据自己的情况，填写每项任务所需的脑力投入及平时的工作方式。',
                'Rate how much mental effort each task would take for you, and describe how you usually like to work.',
              )}
            </li>
            <li>
              {L(
                '查看并评价四份匿名计划。',
                'Look at and rate four anonymous plans.',
              )}
            </li>
            <li>
              {L(
                '选择更愿意采用的计划，并简单说明原因。',
                'Choose the plan you would rather use and briefly explain why.',
              )}
            </li>
          </ul>
        </div>
        <div className="pt-2">
          <button className={primaryButton} onClick={() => setIntroDone(true)}>
            {L('开始体验', 'Start')}
          </button>
        </div>
      </section>,
      undefined,
      true,
    )

  if (noSession)
    return shell(
      <section className={card + ' mx-auto max-w-md space-y-4'}>
        <h2 className="text-lg font-semibold">
          {L('填写参与者编号', 'Participant number')}
        </h2>
        <p className="text-sm leading-6 text-slate-500">
          {L(
            '请填写研究者提前告诉你的编号（例如 T01）。',
            'Please enter the number the researcher gave you (for example T01).',
          )}
        </p>
        <input
          className={inputClass}
          placeholder="T01"
          maxLength={40}
          value={pid}
          onChange={(e) => setPid(e.target.value)}
        />
        <div className="flex justify-between">
          <button className={ghostButton} onClick={() => setIntroDone(false)}>
            {L('上一步', 'Back')}
          </button>
          <button
            className={primaryButton}
            disabled={busy || !pid.trim()}
            onClick={() => void start()}
          >
            {busy ? L('正在开始', 'Starting') : L('开始', 'Start')}
          </button>
        </div>
      </section>,
      undefined,
      true,
    )

  if (!state) return shell(null)

  if (state.ended)
    return shell(
      <section className={card}>
        <h2 className="text-lg font-semibold">
          {L('本次实验已结束', 'This session has ended')}
        </h2>
        <p className="mt-2 text-sm text-slate-600">
          {L(
            '谢谢你的参与。请回到会议中。',
            'Thank you for taking part. Please return to the meeting.',
          )}
        </p>
      </section>,
    )

  if (!state.background)
    return shell(
      <section className={card + ' space-y-7'}>
        <div>
          <h2 className="text-lg font-semibold">
            {L('背景信息', 'About you')}
          </h2>
          <p className="mt-1 text-sm text-slate-500">
            {L(
              '这些信息只用于描述参与者的整体情况，不会用来生成计划。',
              'This is only used to describe the participants as a group. It is not used to make the plans.',
            )}
          </p>
        </div>
        <Choice
          title={L('1. 目前的学历阶段', '1. Current level of study')}
          lang={lang}
          values={BG_STAGES}
          on={(v) => background.stage === v}
          pick={(v) => setBackground({ ...background, stage: v })}
        />
        <label className="block max-w-md space-y-2.5">
          <span className="text-sm font-medium text-slate-800">
            {L('2. 专业方向', '2. Field of study')}
          </span>
          <input
            className={inputClass}
            placeholder={L(
              '例如 工业设计、计算机科学',
              'e.g. industrial design, computer science',
            )}
            maxLength={80}
            value={background.major}
            onChange={(e) =>
              setBackground({ ...background, major: e.target.value })
            }
          />
        </label>
        <Choice
          title={L(
            '3. 平时做学习计划的频率',
            '3. How often do you make study plans?',
          )}
          lang={lang}
          values={BG_FREQ}
          on={(v) => background.frequency === v}
          pick={(v) => setBackground({ ...background, frequency: v })}
        />
        <Choice
          title={L('4. 平时如何做计划', '4. How do you usually plan?')}
          hint={L('可多选', 'Choose all that apply')}
          lang={lang}
          values={[...BG_METHODS, BG_NONE]}
          on={(v) => background.methods.includes(v)}
          pick={(v) => {
            if (v === BG_NONE)
              return setBackground({
                ...background,
                methods: background.methods.includes(BG_NONE) ? [] : [BG_NONE],
              })
            const on = background.methods.includes(v)
            setBackground({
              ...background,
              methods: on
                ? background.methods.filter((x) => x !== v)
                : [...background.methods.filter((x) => x !== BG_NONE), v],
            })
          }}
        />
        <div className="flex justify-end">
          <button
            className={primaryButton}
            disabled={busy || !bgComplete(background)}
            onClick={() =>
              void save({
                background: { ...background, major: background.major.trim() },
              })
            }
          >
            {L('下一步', 'Next')}
          </button>
        </div>
      </section>,
      L('背景信息', 'About you'),
    )

  if (!state.efforts)
    return shell(
      <section className={card}>
        <h2 className="text-lg font-semibold">
          {L('今天的任务', "Today's tasks")}
        </h2>
        <p className="mt-1 text-sm text-slate-500">
          {L(
            '两轮使用同一组任务。请根据自己的情况，评一评每项任务需要投入多少脑力。',
            'Both rounds use the same tasks. For each task, rate how much mental effort it would take for you.',
          )}
        </p>
        <ul className="mt-6 divide-y divide-slate-100">
          {state.tasks.map((t) => (
            <li
              key={t.task_id}
              className="grid gap-4 py-4 md:grid-cols-[1fr_auto] md:items-center"
            >
              <div className="min-w-0">
                <p className="font-medium">
                  {tr(lang, t.title)}
                  <span className="ml-2 rounded-md bg-slate-100 px-1.5 py-0.5 text-xs font-normal text-slate-500">
                    {L('优先级', 'Priority: ')}
                    {tr(lang, t.priority)}
                  </span>
                </p>
                <p className="mt-1 text-xs leading-5 text-slate-500">
                  {tr(lang, t.deliverable)}
                </p>
                <p className="mt-2 text-xs text-slate-500">
                  {t.minutes} {L('分钟', 'min')}
                </p>
              </div>
              <div>
                <p className="mb-2 text-xs text-slate-400">
                  {L('需要投入多少脑力', 'Mental effort needed')}
                </p>
                <div
                  className="flex gap-1"
                  role="group"
                  aria-label={tr(lang, t.title)}
                >
                  {effortLabels[lang].map((label, i) => (
                    <button
                      key={i}
                      type="button"
                      title={label}
                      aria-pressed={efforts[t.task_id] === i + 1}
                      className={
                        option(efforts[t.task_id] === i + 1) +
                        ' w-9 !px-0 text-center'
                      }
                      onClick={() =>
                        setEfforts({ ...efforts, [t.task_id]: i + 1 })
                      }
                    >
                      {i + 1}
                    </button>
                  ))}
                </div>
                <p className="mt-1.5 h-4 text-xs text-slate-400">
                  {efforts[t.task_id]
                    ? effortLabels[lang][efforts[t.task_id] - 1]
                    : L('1 很少，5 很多', '1 very little, 5 very much')}
                </p>
              </div>
            </li>
          ))}
        </ul>
        <div className="mt-6 flex justify-end">
          <button
            className={primaryButton}
            disabled={
              busy ||
              !state.tasks.every((t) => efforts[t.task_id] !== undefined)
            }
            onClick={() =>
              void save({ efforts, mark: 'profile_started' }).then((ok) => {
                if (ok) setDim(0)
              })
            }
          >
            {L('下一步', 'Next')}
          </button>
        </div>
      </section>,
      L('脑力评分', 'Effort'),
    )

  if (!state.profile.submitted_at) {
    const groups = state.questionnaire
    const group = groups[dim]
    const a4 = answers['4a']
    const shows4b =
      a4?.status === 'task_dependent' ||
      (a4?.status === 'explicit' && a4.value === 'scheduled')
    const answered = (q: Question) => {
      const a = answers[q.id]
      if (q.id === '1b') return true
      if (q.id === '4b' && !shows4b) return true
      if (q.id === '3a' && a?.status === 'explicit' && a.value === 'other') {
        const m = a.custom_minutes
        return (
          typeof m === 'number' && Number.isInteger(m) && m >= 10 && m <= 180
        )
      }
      return !!a && (a.status !== 'task_dependent' || !!a.note?.trim())
    }
    const groupDone = (g: Group) => g.questions.every(answered)
    const setAnswer = (id: string, answer: Answer | null) =>
      setAnswers((cur) => {
        const next = { ...cur }
        if (answer) next[id] = answer
        else delete next[id]
        return next
      })
    const clean = () => {
      const out: Record<string, Answer> = {}
      for (const [k, v] of Object.entries(answers))
        if (k !== '4b' || shows4b) out[k] = v
      return out
    }
    return shell(
      <div className="grid gap-5 md:grid-cols-[200px_1fr]">
        <aside>
          <ol className="space-y-1">
            {groups.map((g, i) => (
              <li key={g.dimension}>
                <button
                  type="button"
                  onClick={() => setDim(i)}
                  className={
                    'flex w-full items-center justify-between rounded-lg px-3 py-2 text-left text-sm ' +
                    (dim === i
                      ? 'bg-[#F4F2FB] font-medium text-[#5B4FB0]'
                      : 'text-slate-600 hover:bg-slate-100/70')
                  }
                >
                  <span>{tr(lang, g.name)}</span>
                  {groupDone(g) && <span className="text-[#2F8784]">✓</span>}
                </button>
              </li>
            ))}
          </ol>
        </aside>
        <section className={card}>
          <p className="text-xs text-slate-400">
            {L('你平时的工作方式', 'How you usually work')}, {dim + 1} /{' '}
            {groups.length}
          </p>
          <h2 className="mt-1 text-lg font-semibold">{tr(lang, group.name)}</h2>
          <div className="mt-6 space-y-8">
            {group.questions
              .filter((q) => q.id !== '4b' || shows4b)
              .map((q) => (
                <QuestionBlock
                  key={q.id}
                  q={q}
                  a={answers[q.id]}
                  lang={lang}
                  set={(v) => setAnswer(q.id, v)}
                />
              ))}
          </div>
          {dim === groups.length - 1 && (
            <label className="mt-8 flex items-center gap-2 text-sm text-slate-600">
              <input
                type="checkbox"
                className="h-4 w-4 accent-[#6E62C2]"
                checked={confirmed}
                onChange={(e) => setConfirmed(e.target.checked)}
              />
              {L('我已确认以上回答', 'I have checked my answers')}
            </label>
          )}
          <div className="mt-8 flex justify-between">
            <button
              className={ghostButton}
              disabled={dim === 0}
              onClick={() => setDim(dim - 1)}
            >
              {L('上一项', 'Previous')}
            </button>
            {dim < groups.length - 1 ? (
              <button
                className={primaryButton}
                disabled={!groupDone(group) || busy}
                onClick={() =>
                  void save({
                    profile: { answers: clean(), confirmed, submit: false },
                  }).then((ok) => ok && setDim(dim + 1))
                }
              >
                {L('下一项', 'Next')}
              </button>
            ) : (
              <button
                className={primaryButton}
                disabled={busy || !groups.every(groupDone) || !confirmed}
                onClick={() =>
                  void save({
                    profile: { answers: clean(), confirmed, submit: true },
                  })
                }
              >
                {busy ? L('正在提交', 'Submitting') : L('完成', 'Done')}
              </button>
            )}
          </div>
        </section>
      </div>,
      L('工作方式', 'How you work'),
    )
  }

  if (current === null)
    return shell(
      <section className={card}>
        <h2 className="text-lg font-semibold">{L('全部完成', 'All done')}</h2>
        <p className="mt-2 text-sm leading-6 text-slate-600">
          {L(
            '谢谢你的参与，你的回答都已保存。请回到会议中，研究者会和你简单交流。',
            'Thank you for taking part. Your answers have been saved. Please return to the meeting; the researcher will have a short chat with you.',
          )}
        </p>
      </section>,
    )

  const round = state.rounds[current]
  const name = ROUND_NAMES[lang][current]
  const deadline = round.tasks.reduce(
    (m, t) => (t.deadline > m ? t.deadline : m),
    '00:00',
  )

  // Between the rounds: shown once, after round 1 is submitted (or skipped by the researcher).
  if (current === 1 && !state.transition_seen)
    return shell(
      <section className={card + ' mx-auto max-w-2xl space-y-4'}>
        <h2 className="text-lg font-semibold">
          {state.rounds[0].skipped
            ? L('进入第二轮', 'On to round 2')
            : L('第一轮已完成', 'Round 1 complete')}
        </h2>
        <p className={text}>
          {state.rounds[0].skipped
            ? L(
                '下一轮的任务相同，但可用时间有所变化。你的工作方式和脑力评分将沿用，请根据新的时间条件评价计划。',
                'The next round has the same tasks, but the available time is different. Your work style and effort ratings will be kept. Please rate the plans under the new time conditions.',
              )
            : L(
                '第一轮已完成。下一轮的任务相同，但可用时间有所变化。你的工作方式和脑力评分将沿用，请根据新的时间条件重新评价计划。',
                'Round 1 is complete. The next round has the same tasks, but the available time is different. Your work style and effort ratings will be kept. Please rate the plans again under the new time conditions.',
              )}
        </p>
        <div className="pt-2">
          <button
            className={primaryButton}
            disabled={busy}
            onClick={() => void save({ mark: 'transition_seen' })}
          >
            {L('进入第二轮', 'Go to round 2')}
          </button>
        </div>
      </section>,
    )

  if (!round.run)
    return shell(
      <section className={card + ' space-y-5'}>
        <div>
          <p className="text-xs text-slate-400">{name}</p>
          <h2 className="mt-1 text-lg font-semibold">
            {L(
              '今天，你准备推进一门课程的学习',
              'Today, you plan to make progress on a course',
            )}
          </h2>
        </div>
        {/* The same wording in both rounds; only the available time changes. */}
        <div className={text + ' space-y-3'}>
          <p>
            {L(
              `想象今天你准备集中处理一门熟悉课程的学习任务：完成一篇课程分析和一组练习，同时阅读材料、观看讲解，并整理复习卡片。你希望在今晚 ${deadline} 前完成这些内容。`,
              `Imagine that today you plan to focus on study tasks for a course you know well: write a course analysis and do a set of exercises, read some material, watch a lecture, and make review flashcards. You would like to finish all of this by ${deadline} tonight.`,
            )}
          </p>
          <p>
            {L(
              '这一天也有其他已经确定的安排，因此只有下面三个时间段可以用于学习。请结合自己平时的工作习惯，想象你会如何度过这一天。',
              'You also have other fixed commitments today, so only the three time slots below can be used for studying. Think about how you usually work, and imagine how you would spend this day.',
            )}
          </p>
        </div>
        <div>
          <p className="text-sm font-medium text-slate-700">
            {L('今天可以用于学习的时间', 'Time you can use for studying today')}
          </p>
          <DayBar windows={round.available_windows} lang={lang} />
          <p className="mt-1 text-sm tabular-nums text-[#3B3470] sm:hidden">
            {round.available_windows
              .map((w) => `${periodName(w.start, lang)} ${w.start}–${w.end}`)
              .join(L('，', ', '))}
          </p>
          <p className="mt-2 text-sm text-slate-500">
            {L(
              '灰色时段已有安排，不能用于这些学习任务。可用时间不必全部用满。',
              'Grey times are already taken and cannot be used for these tasks. You do not have to use all of the available time.',
            )}
          </p>
        </div>
        <table className="w-full text-left text-sm">
          <thead className="text-xs text-slate-400">
            <tr>
              <th className="py-2 font-medium">{L('任务', 'Task')}</th>
              <th className="py-2 font-medium whitespace-nowrap">
                {L('用时', 'Time')}
              </th>
              <th className="py-2 font-medium whitespace-nowrap">
                {L('优先级', 'Priority')}
              </th>
            </tr>
          </thead>
          <tbody>
            {round.tasks.map((t) => (
              <tr key={t.task_id} className="border-t border-slate-100">
                <td className="py-2 pr-3">{tr(lang, t.title)}</td>
                <td className="py-2 pr-3 text-slate-500 whitespace-nowrap">
                  {t.minutes} {L('分钟', 'min')}
                </td>
                <td className="py-2 text-slate-500">{tr(lang, t.priority)}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <p className="text-sm text-slate-500">
          {lang === 'en' ? (
            <>
              All materials are ready.{' '}
              <strong className="rounded bg-amber-100 px-1 font-medium text-slate-900">
                The five tasks are independent and do not have to be done in the
                order of the table.
              </strong>{' '}
              Each time already includes preparing and checking.
            </>
          ) : (
            <>
              所有材料都已准备好，
              <strong className="rounded bg-amber-100 px-1 font-medium text-slate-900">
                五项任务可以独立进行，无须按表格顺序完成。
              </strong>
              每项用时已包含准备和检查。
            </>
          )}
        </p>
        <div className="rounded-xl border border-slate-200 px-4 py-4">
          <p className="text-sm font-medium text-slate-800">
            {L(
              '开始之前请确认：今天上午可以用于学习的时间是？',
              'Before you start, please check: which morning time can you use for studying today?',
            )}
          </p>
          <div className="mt-3 flex flex-wrap gap-2">
            {round.check.options.map((o) => (
              <button
                key={o}
                type="button"
                disabled={busy || round.check.passed}
                aria-pressed={round.check.passed && checkPick === o}
                className={option(checkPick === o)}
                onClick={() => void answerCheck(current, o)}
              >
                {o === 'none'
                  ? L('上午不能用于学习', 'The morning cannot be used')
                  : o}
              </button>
            ))}
          </div>
          {checkWrong && !round.check.passed && (
            <p className="mt-2 text-sm text-amber-700">
              {L(
                '不太对，请再看一下上面的时间，然后重新选择。',
                'Not quite. Please look at the times above again and choose once more.',
              )}
            </p>
          )}
          {round.check.passed && (
            <p className="mt-2 text-sm text-[#2F8784]">
              {L('回答正确。', 'Correct.')}
            </p>
          )}
        </div>
        <p className={text}>
          {L(
            '请代入这一天，接下来你将看到四份不同的安排，并根据自己的习惯逐一评价。',
            'Imagine yourself in this day. Next you will see four different plans and rate each one according to your own habits.',
          )}
        </p>
        <div className="flex items-center justify-end gap-3">
          {queued && (
            <span className="text-xs text-slate-400">
              {L(
                '前面还有计划在生成，正在排队',
                'Other plans are being generated; waiting in line',
              )}
            </span>
          )}
          <button
            className={primaryButton}
            disabled={busy || !round.check.passed}
            onClick={() => void generate(current)}
          >
            {busy
              ? L('正在开始', 'Starting')
              : L('生成四份计划', 'Generate four plans')}
          </button>
        </div>
      </section>,
      name,
    )

  if (round.run === 'generating')
    return shell(
      <section className={card}>
        <p className="text-xs text-slate-400">{name}</p>
        <h2 className="mt-1 text-lg font-semibold">
          {L('正在生成四份计划', 'Generating four plans')}
        </h2>
        <p className="mt-2 text-sm text-slate-500">
          {L(
            '大约需要半分钟到一分钟，请稍候，页面会自动继续。',
            'This takes about half a minute to a minute. Please wait; the page will continue by itself.',
          )}
        </p>
      </section>,
      name,
    )

  if (round.run === 'failed')
    return shell(
      <section className={card}>
        <p className="text-xs text-slate-400">{name}</p>
        <h2 className="mt-1 text-lg font-semibold">
          {L(
            '这一轮的计划暂时无法生成',
            'The plans for this round could not be generated',
          )}
        </h2>
        <p className="mt-2 text-sm leading-6 text-slate-600">
          {current === 0
            ? L(
                '你填写的内容都已保存。请点“继续”进入下一轮。',
                'Your answers have been saved. Please click Continue to go to the next round.',
              )
            : L(
                '你填写的内容都已保存。请点“继续”完成本次实验。',
                'Your answers have been saved. Please click Continue to finish.',
              )}
        </p>
        <div className="mt-5">
          <button
            className={primaryButton}
            disabled={busy}
            onClick={() => void continueFailed(current)}
          >
            {L('继续', 'Continue')}
          </button>
        </div>
      </section>,
      name,
    )

  return shell(
    <div className="space-y-3">
      <p className="text-xs text-slate-400">{name}</p>
      <ParticipantEval
        key={current}
        runId={'round' + current}
        endpoint={`participant/rounds/${current}/evaluation`}
        lang={lang}
        onSubmitted={() => void refresh()}
      />
    </div>,
    name,
  )
}

/** The day as one bar: available windows in colour with their times, everything else grey. */
function DayBar({
  windows,
  lang,
}: {
  windows: { start: string; end: string }[]
  lang: Lang
}) {
  const m = (t: string) => Number(t.slice(0, 2)) * 60 + Number(t.slice(3, 5))
  const from = Math.floor(Math.min(...windows.map((w) => m(w.start))) / 60) * 60
  const to = Math.max(...windows.map((w) => m(w.end)))
  const pct = (x: number) => ((x - from) / (to - from)) * 100
  const ticks: number[] = []
  for (let h = from; h <= to - 60; h += 180) ticks.push(h)
  return (
    <div className="mt-3">
      <div className="relative h-14 overflow-hidden rounded-lg bg-[repeating-linear-gradient(135deg,#EEF0F4,#EEF0F4_6px,#E3E6EC_6px,#E3E6EC_12px)]">
        {windows.map((w) => (
          <div
            key={w.start}
            className="absolute inset-y-0 flex flex-col justify-center border-x border-white bg-[#E3DFF5] px-2 text-[#3B3470]"
            style={{
              left: pct(m(w.start)) + '%',
              width: pct(m(w.end)) - pct(m(w.start)) + '%',
            }}
          >
            <span className="truncate text-[11px] text-[#6E62C2]">
              {periodName(w.start, lang)}
            </span>
            <span className="truncate text-xs font-medium tabular-nums sm:text-sm">
              {w.start}–{w.end}
            </span>
          </div>
        ))}
      </div>
      <div className="relative mt-1 h-4 text-[11px] text-slate-400">
        {ticks.map((t) => (
          <span
            key={t}
            className="absolute -translate-x-1/2 tabular-nums first:translate-x-0"
            style={{ left: pct(t) + '%' }}
          >
            {String(t / 60).padStart(2, '0')}:00
          </span>
        ))}
        <span className="absolute right-0 tabular-nums">
          {String(Math.floor(to / 60)).padStart(2, '0')}:
          {String(to % 60).padStart(2, '0')}
        </span>
      </div>
    </div>
  )
}

/** A question may carry a short instruction after its question mark; show that part on its own line. */
function questionParts(text: string): [string, string] {
  const m = text.match(/^(.*?[？?])\s*(.+)$/)
  return m ? [m[1], m[2]] : [text, '']
}

function periodName(start: string, lang: Lang) {
  const h = Number(start.slice(0, 2))
  if (h < 12) return lang === 'en' ? 'Morning' : '上午'
  if (h < 18) return lang === 'en' ? 'Afternoon' : '下午'
  return lang === 'en' ? 'Evening' : '晚上'
}

function currentRound(s: State): number | null {
  for (let i = 0; i < s.rounds.length; i++)
    if (!roundDone(s.rounds[i])) return i
  return null
}

function Choice({
  title,
  hint,
  values,
  on,
  pick,
  lang,
}: {
  title: string
  hint?: string
  values: string[]
  on: (v: string) => boolean
  pick: (v: string) => void
  lang: Lang
}) {
  return (
    <div className="space-y-2.5">
      <p className="text-sm font-medium text-slate-800">
        {title}
        {hint && (
          <span className="ml-2 text-xs font-normal text-slate-400">
            {hint}
          </span>
        )}
      </p>
      <div className="flex flex-wrap gap-2">
        {values.map((v) => (
          <button
            key={v}
            type="button"
            aria-pressed={on(v)}
            className={option(on(v))}
            onClick={() => pick(v)}
          >
            {tr(lang, v)}
          </button>
        ))}
      </div>
    </div>
  )
}

function QuestionBlock({
  q,
  a,
  set,
  lang,
}: {
  q: Question
  a: Answer | undefined
  set: (a: Answer | null) => void
  lang: Lang
}) {
  const L = pick(lang)
  const selected = a?.status === 'explicit' ? a.value : undefined
  return (
    <div className="space-y-3">
      <p className="text-sm leading-6 text-slate-700">
        {
          questionParts(
            tr(lang, q.text)
              .replace('（多选）', '')
              .replace('（多选，可跳过）', ''),
          )[0]
        }
        {q.multi && (
          <span className="ml-2 text-xs text-slate-400">
            {L('可多选', 'Choose all that apply')}
            {q.id === '1b' ? L('，可跳过', '; optional') : ''}
          </span>
        )}
      </p>
      {questionParts(tr(lang, q.text))[1] && (
        <p className="-mt-2 text-xs text-slate-400">
          {questionParts(tr(lang, q.text))[1]}
        </p>
      )}
      <div className="flex flex-wrap gap-2">
        {q.options.map((o) => {
          const on = q.multi
            ? Array.isArray(selected) && selected.includes(o.value)
            : selected === o.value
          return (
            <button
              key={o.value}
              type="button"
              aria-pressed={on}
              className={option(on)}
              onClick={() => {
                if (!q.multi) return set({ status: 'explicit', value: o.value })
                const cur = Array.isArray(selected) ? selected : []
                const next = on
                  ? cur.filter((v) => v !== o.value)
                  : [...cur, o.value]
                set(next.length ? { status: 'explicit', value: next } : null)
              }}
            >
              {tr(lang, o.label)}
            </button>
          )
        })}
        {q.id === '3a' && (
          <button
            type="button"
            aria-pressed={a?.status === 'no_preference'}
            className={option(a?.status === 'no_preference')}
            onClick={() => set({ status: 'no_preference' })}
          >
            {L(
              '看任务而定或没有固定偏好',
              'Depends on the task, or no fixed preference',
            )}
          </button>
        )}
      </div>
      <div
        className={'flex flex-wrap gap-4 ' + (q.id === '3a' ? 'hidden' : '')}
      >
        <button
          type="button"
          aria-pressed={a?.status === 'task_dependent'}
          className={textOption(a?.status === 'task_dependent')}
          onClick={() => set({ status: 'task_dependent', note: '' })}
        >
          {L('看任务而定', 'Depends on the task')}
        </button>
        <button
          type="button"
          aria-pressed={a?.status === 'no_preference'}
          className={textOption(a?.status === 'no_preference')}
          onClick={() => set({ status: 'no_preference' })}
        >
          {L('没有固定偏好', 'No fixed preference')}
        </button>
      </div>
      {a?.status === 'task_dependent' && (
        <input
          className={inputClass}
          aria-label={q.id}
          placeholder={L('什么任务怎样安排', 'Which tasks, and how')}
          value={a.note || ''}
          onChange={(e) =>
            set({ status: 'task_dependent', note: e.target.value })
          }
        />
      )}
      {q.id === '3a' && a?.status === 'explicit' && a.value === 'other' && (
        <label className="flex items-center gap-2 text-sm text-slate-500">
          {L('具体分钟数', 'Minutes')}
          <input
            className={inputClass + ' !w-24'}
            type="number"
            min={10}
            max={180}
            placeholder="50"
            value={a.custom_minutes ?? ''}
            onChange={(e) =>
              set({
                status: 'explicit',
                value: 'other',
                ...(e.target.value
                  ? { custom_minutes: Number(e.target.value) }
                  : {}),
              })
            }
          />
          <span className="text-xs text-slate-400">10–180</span>
        </label>
      )}
      {q.id === '4b' && a?.status === 'explicit' && a.value === '20plus' && (
        <label className="flex items-center gap-2 text-sm text-slate-500">
          {L('具体分钟数', 'Minutes')}
          <input
            className={inputClass + ' !w-24'}
            type="number"
            min={20}
            max={120}
            placeholder="20"
            value={a.custom_minutes ?? ''}
            onChange={(e) =>
              set({
                status: 'explicit',
                value: '20plus',
                ...(e.target.value
                  ? { custom_minutes: Number(e.target.value) }
                  : {}),
              })
            }
          />
        </label>
      )}
    </div>
  )
}
