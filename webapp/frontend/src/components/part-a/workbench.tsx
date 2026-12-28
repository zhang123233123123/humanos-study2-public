'use client'

import { useEffect, useRef, useState } from 'react'
import { ChoicePicker } from './choice-picker'
import { ParticipantEval } from './participant-eval'
import { SessionsConsole } from './sessions-console'

type Window = { start_at: string; end_at: string; title?: string }
type Task = {
  task_id: string
  title: string
  deliverable: string
  estimated_minutes: number
  priority: string
  deadline: string
  earliest_start: string
  minimum_chunk_minutes: number
}
type Scenario = {
  scenario_id: string
  title: string
  constraint_condition: string
  tasks: Task[]
}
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
type Dimension = {
  name: string
  status_label: string
  preference: string | null
  applies_when: string | null
  exceptions: string | null
  user_confirmed: boolean
}
type ProfileRecord = {
  dimensions: Record<string, Dimension>
  planning_values: Record<string, unknown>
}
type Catalog = { scenarios: Scenario[]; model: string; questionnaire: Group[] }
type Messages = { role: string; content: string }[]
type Block = Window & { task_id: string; title: string; minutes: number }
type Break = Window & { minutes: number }
type Check = {
  valid: boolean
  violations: string[]
  blocks: Block[]
  breaks?: Break[]
}
type Preview = {
  preview_hash: string
  scenario_id: string
  scenario_title: string
  profile_id: string
  profile?: ProfileRecord
  model: string
  common: {
    date: string
    timezone: string
    availability: Window[]
    fixed_events: Window[]
  }
  conditions: { id: string; label: string; messages: Messages }[]
  parameters: object
  precheck: {
    can_attempt: boolean
    issues: string[]
    work_minutes: number
    net_available_minutes: number
  }
}
type Attempt = {
  number: number
  status: string
  messages: Messages
  request?: object
  raw_content?: string
  validation?: Check
  error?: string
}
type Result = {
  id: string
  label: string
  status: string
  error?: string
  explanation?: string
  final?: Check
  attempts: Attempt[]
  previous_rounds?: { attempts: Attempt[]; status: string; ended_at: string }[]
  first_round_status?: string
  profile_match?: {
    p3_preference: string | null
    long_task_preference: string | null
    longest_minutes: number
    over_max: {
      title: string
      start_at: string
      end_at: string
      minutes: number
    }[]
    under_min: {
      title: string
      start_at: string
      end_at: string
      minutes: number
    }[]
    long_tasks: {
      title: string
      minutes: number
      segments: number
      separated: boolean
      separation?: 'task' | 'fixed' | 'break_only' | null
    }[]
    split_tasks?: {
      title: string
      segments: number
      separation: 'task' | 'fixed' | 'break_only' | null
    }[]
    break_count?: number
    explanation_mentions_tradeoff: boolean
    tradeoff_words: string[]
  }
}
type Run = {
  id: string
  created_at: string
  status: string
  scenario_id: string
  profile_id: string
  preview: Preview
  results: Result[]
  evaluation?: {
    status: string
    mapping: Record<string, string>
    ratings: Record<string, Record<string, number | 'na'>>
    choice: string | null
    choice_dims: string[]
    choice_reason: string
    feedback: string
    submitted_at: string | null
  }
  researcher_notes?: {
    interview: string
    issues: string
    regenerated: boolean
    regenerate_reason: string
  }
  input?: { background?: Background }
}
type RunSummary = Pick<
  Run,
  'id' | 'created_at' | 'status' | 'scenario_id' | 'profile_id'
> & {
  evaluation_status?: string | null
}
type Mode = 'researcher' | 'participant'
// Background is for describing the sample only; it is never sent to the planning model.
type Background = {
  stage: string
  major: string
  frequency: string
  methods: string[]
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
const bgComplete = (b: Background) =>
  !!b.stage && !!b.major.trim() && !!b.frequency && b.methods.length > 0
const FORM_KEY = 'humanos_parta_form'
const EVAL_KEY = 'humanos_parta_eval_run'
function stored<T>(key: string): T | null {
  try {
    const v = window.localStorage.getItem(key)
    return v ? (JSON.parse(v) as T) : null
  } catch {
    return null
  }
}
function store(key: string, value: unknown) {
  try {
    if (value === null) window.localStorage.removeItem(key)
    else window.localStorage.setItem(key, JSON.stringify(value))
  } catch {
    /* storage unavailable: the page still works, it only cannot restore after refresh */
  }
}

const effortLabels = ['很少', '比较少', '一般', '比较多', '很多']
const stateNames: Record<string, string> = {
  queued: '等待调用',
  running: '正在生成',
  valid: '通过',
  invalid: '时间校验未通过',
  error: '调用失败',
  interrupted: '已中断',
  completed: '全部通过',
  completed_with_errors: '有条件未通过',
  calling: '正在调用',
}
// Muted palette: violet for structure and selection, teal for status and breaks.
const V = {
  text: 'text-[#5B4FB0]',
  bg: 'bg-[#F4F2FB]',
  border: 'border-[#E3DFF5]',
  solid: 'bg-[#6E62C2]',
}
const T = {
  text: 'text-[#2F8784]',
  bg: 'bg-[#EDF6F5]',
  border: 'border-[#CFE7E5]',
}
const card = 'rounded-2xl border border-slate-200/80 bg-white p-6'
const inputClass =
  'w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm text-slate-800 focus:border-[#B9B0E6] focus:outline-none focus:ring-2 focus:ring-[#E3DFF5] disabled:opacity-50'
const ghostButton =
  'rounded-lg border border-slate-200 bg-white px-4 py-2 text-sm text-slate-600 hover:border-[#C9C2EC] hover:text-[#5B4FB0] disabled:cursor-not-allowed disabled:opacity-40'
const primaryButton =
  'rounded-lg bg-[#6E62C2] px-5 py-2.5 text-sm font-medium text-white hover:bg-[#6155B5] disabled:cursor-not-allowed disabled:opacity-40'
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

const SEPARATION: Record<string, string> = {
  task: '以其他任务分隔',
  fixed: '以固定事项分隔',
  break_only: '仅以短休息或空档分隔',
}
function shortBreakPlans(run: Run) {
  const letter: Record<string, string> = {}
  for (const [l, c] of Object.entries(run.evaluation?.mapping || {}))
    letter[c] = l
  return run.results
    .filter((r) =>
      (r.profile_match?.split_tasks || []).some(
        (t) => t.separation === 'break_only',
      ),
    )
    .map((r) => (letter[r.id] ? `方案 ${letter[r.id]}（${r.label}）` : r.label))
}
async function api<T>(path: string, body?: object): Promise<T> {
  const response = await fetch('/api/part-a/' + path, {
    method: body ? 'POST' : 'GET',
    headers: { 'Content-Type': 'application/json' },
    body: body ? JSON.stringify(body) : undefined,
    cache: 'no-store',
  })
  const data = await response.json()
  if (!response.ok)
    throw new Error(data.message || `请求失败（${response.status}）`)
  return data.data
}
function Json({ value }: { value: unknown }) {
  return (
    <pre className="max-h-[34rem] overflow-auto whitespace-pre-wrap break-words rounded-lg bg-slate-950 p-4 text-xs leading-relaxed text-slate-100">
      {JSON.stringify(value, null, 2)}
    </pre>
  )
}
function clock(value: string, timezone: string) {
  return new Intl.DateTimeFormat('zh-CN', {
    timeZone: timezone,
    hour: '2-digit',
    minute: '2-digit',
    hourCycle: 'h23',
  }).format(new Date(value))
}
function exportRun(run: Run) {
  const url = URL.createObjectURL(
    new Blob([JSON.stringify(run, null, 2)], { type: 'application/json' }),
  )
  const a = document.createElement('a')
  a.href = url
  a.download = `PartA_${run.profile_id}_${run.scenario_id}_${run.id}.json`
  a.click()
  URL.revokeObjectURL(url)
}
function ProfileTable({ record }: { record: ProfileRecord }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[640px] text-left text-sm">
        <thead className="text-slate-500">
          <tr>
            <th className="p-2 font-medium">维度</th>
            <th className="p-2 font-medium">回答状态</th>
            <th className="p-2 font-medium">偏好</th>
            <th className="p-2 font-medium">用户确认</th>
          </tr>
        </thead>
        <tbody>
          {Object.entries(record.dimensions).map(([key, d]) => (
            <tr key={key} className="border-t border-slate-100 align-top">
              <td className="p-2 font-medium text-[#5B4FB0]">
                {key} {d.name}
              </td>
              <td className="p-2">{d.status_label}</td>
              <td className="p-2">{d.preference || '无'}</td>
              <td className="p-2">{d.user_confirmed ? '已确认' : '未确认'}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

export default function PartAWorkbench() {
  const [catalog, setCatalog] = useState<Catalog | null>(null)
  const [scenarioId, setScenarioId] = useState('')
  const [participant, setParticipant] = useState('')
  const [answers, setAnswers] = useState<Record<string, Answer>>({})
  const [confirmed, setConfirmed] = useState(false)
  const [background, setBackground] = useState<Background>(EMPTY_BG)
  const [bgPage, setBgPage] = useState(true)
  // Participant mode opens on an introduction page before the background questions.
  const [introPage, setIntroPage] = useState(true)
  // Browser timestamps for the Profile pages, sent with the run; not shown to the model.
  const [profileTiming, setProfileTiming] = useState<{
    started?: string
    finished?: string
  }>({})
  const [confirmNextSet, setConfirmNextSet] = useState(false)
  const [step, setStep] = useState(0)
  const [dim, setDim] = useState(0)
  const [values, setValues] = useState<Record<string, number>>({})
  const [durations, setDurations] = useState<Record<string, string>>({})
  const [deadlines, setDeadlines] = useState<Record<string, string>>({})
  const [preview, setPreview] = useState<Preview | null>(null)
  const [run, setRun] = useState<Run | null>(null)
  const [history, setHistory] = useState<RunSummary[]>([])
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [loading, setLoading] = useState(true)
  // The participant side now lives at /part-a/session (participant-app.tsx). This page is researcher-only;
  // the old in-page participant mode is kept switched off.
  const mode = 'researcher' as Mode
  const [view, setView] = useState<'sessions' | 'tool'>('sessions')
  const [evalRunId, setEvalRunId] = useState<string | null>(null)
  const [restored, setRestored] = useState(false)
  const [confirmReset, setConfirmReset] = useState(false)
  const [notes, setNotes] = useState({
    interview: '',
    issues: '',
    regenerated: false,
    regenerate_reason: '',
  })
  const [notesState, setNotesState] = useState('')
  const inputRevision = useRef(0)
  const selectionRevision = useRef(0)
  const pendingStart = useRef<{ payload: object } | null>(null)
  const scenario = catalog?.scenarios.find((s) => s.scenario_id === scenarioId)
  const runId = run?.id
  const [regenerating, setRegenerating] = useState(false)
  const [pollTick, setPollTick] = useState(0)
  async function regenerate(condition: string) {
    if (!run) return
    setRegenerating(true)
    setError('')
    try {
      const fresh = await api<Run>('runs/' + run.id + '/regenerate', {
        condition,
      })
      setRun(fresh)
      setPollTick((t) => t + 1)
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setRegenerating(false)
    }
  }
  const active = run?.status === 'running' || run?.status === 'queued'
  const a4 = answers['4a']
  const shows4b =
    a4?.status === 'task_dependent' ||
    (a4?.status === 'explicit' && a4.value === 'scheduled')
  function invalidate() {
    inputRevision.current++
    setPreview(null)
    pendingStart.current = null
    setError('')
  }
  function setAnswer(id: string, answer: Answer | null) {
    invalidate()
    setAnswers((current) => {
      const next = { ...current }
      if (answer) next[id] = answer
      else delete next[id]
      return next
    })
  }
  async function load() {
    setLoading(true)
    setError('')
    try {
      const [c, h] = await Promise.all([
        api<Catalog>('catalog'),
        api<RunSummary[]>('runs'),
      ])
      setCatalog(c)
      setHistory(h)
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setLoading(false)
    }
  }
  useEffect(() => {
    void load()
    // Restore the form and the participant's current record after a refresh.
    const f = stored<{
      scenarioId: string
      participant: string
      answers: Record<string, Answer>
      values: Record<string, number>
      durations: Record<string, string>
      deadlines: Record<string, string>
      confirmed: boolean
      step: number
      dim: number
      background?: Background
      bgPage?: boolean
      introPage?: boolean
      profileTiming?: { started?: string; finished?: string }
    }>(FORM_KEY)
    if (f) {
      setScenarioId(f.scenarioId || '')
      setParticipant(f.participant || '')
      setAnswers(f.answers || {})
      setValues(f.values || {})
      setDurations(f.durations || {})
      setDeadlines(f.deadlines || {})
      setConfirmed(!!f.confirmed)
      setDim(f.dim || 0)
      setStep(f.step === 1 ? 1 : 0)
      setBackground({ ...EMPTY_BG, ...(f.background || {}) })
      setBgPage(f.bgPage !== false)
      setIntroPage(f.introPage !== false)
      setProfileTiming(f.profileTiming || {})
    }
    const e = stored<string>(EVAL_KEY)
    if (e) setEvalRunId(e)
    setRestored(true)
  }, [])
  useEffect(() => {
    if (!restored) return
    store(FORM_KEY, {
      scenarioId,
      participant,
      answers,
      values,
      durations,
      deadlines,
      confirmed,
      step: Math.min(step, 1),
      dim,
      background,
      bgPage,
      introPage,
      profileTiming,
    })
  }, [
    restored,
    scenarioId,
    participant,
    answers,
    values,
    durations,
    deadlines,
    confirmed,
    step,
    dim,
    background,
    bgPage,
    introPage,
    profileTiming,
  ])
  useEffect(() => {
    if (
      restored &&
      mode === 'participant' &&
      !bgPage &&
      step === 1 &&
      !evalRunId &&
      !profileTiming.started
    )
      setProfileTiming({ started: new Date().toISOString() })
  }, [restored, mode, bgPage, step, evalRunId, profileTiming.started])
  useEffect(() => {
    if (restored) store(EVAL_KEY, evalRunId)
  }, [restored, evalRunId])
  useEffect(() => {
    // Participant mode: follow the generation of the participant's record until it finishes.
    if (mode !== 'participant' || !evalRunId) return
    let stopped = false
    const poll = async () => {
      try {
        const fresh = await api<Run>('runs/' + evalRunId)
        if (!stopped) setRun(fresh)
        return ['running', 'queued'].includes(fresh.status)
      } catch (e) {
        if (!stopped) setError('读取生成记录失败：' + (e as Error).message)
        return false
      }
    }
    void poll()
    const timer = setInterval(async () => {
      if (!(await poll())) clearInterval(timer)
    }, 2500)
    return () => {
      stopped = true
      clearInterval(timer)
    }
  }, [mode, evalRunId, pollTick])
  useEffect(() => {
    const n = run?.researcher_notes
    setNotes({
      interview: n?.interview || '',
      issues: n?.issues || '',
      regenerated: !!n?.regenerated,
      regenerate_reason: n?.regenerate_reason || '',
    })
  }, [run?.id, run?.researcher_notes])
  useEffect(() => setNotesState(''), [run?.id])
  useEffect(() => {
    if (!active || !runId) return
    let stopped = false
    const id = runId
    const poll = async () => {
      try {
        const fresh = await api<Run>('runs/' + id)
        if (!stopped) {
          setRun((current) => (current?.id === id ? fresh : current))
          setError('')
        }
        if (!stopped && !['running', 'queued'].includes(fresh.status))
          setHistory(await api<RunSummary[]>('runs'))
      } catch (e) {
        if (!stopped)
          setError('状态查询失败，记录仍保存在后端：' + (e as Error).message)
      }
    }
    const timer = setInterval(() => void poll(), 2500)
    return () => {
      stopped = true
      clearInterval(timer)
    }
  }, [runId, active])
  function payload() {
    if (!scenario || !catalog) throw new Error('请先选择任务素材。')
    if (!/^[A-Za-z0-9_-]{1,40}$/.test(participant.trim()))
      throw new Error('请填写参与者编号（字母、数字、短横线）。')
    const efforts: Record<string, number> = {},
      overrides: Record<string, number> = {},
      deadlineOverrides: Record<string, string> = {}
    for (const t of scenario.tasks) {
      if (!values[t.task_id])
        throw new Error(`请选择「${t.title}」的脑力投入。`)
      efforts[t.task_id] = values[t.task_id]
      const duration = durations[t.task_id] ?? String(t.estimated_minutes)
      if (!duration.trim()) throw new Error(`请填写「${t.title}」的时长。`)
      overrides[t.task_id] = Number(duration)
      const deadline = deadlines[t.task_id] ?? t.deadline
      if (!/^(?:[01][0-9]|2[0-3]):[0-5][0-9]$/.test(deadline))
        throw new Error(`请填写「${t.title}」的截止时间。`)
      if (deadline <= t.earliest_start)
        throw new Error(
          `「${t.title}」的截止时间必须晚于 ${t.earliest_start}。`,
        )
      deadlineOverrides[t.task_id] = deadline
    }
    const out: Record<string, Answer> = {}
    for (const q of catalog.questionnaire.flatMap((g) => g.questions)) {
      if (q.id === '4b' && !shows4b) continue
      const a = answers[q.id]
      if (!a) {
        if (q.id === '1b') continue
        throw new Error(`请回答 Profile 第 ${q.id} 题。`)
      }
      if (a.status === 'task_dependent' && !a.note?.trim())
        throw new Error(`第 ${q.id} 题选了“看任务而定”，请补充说明。`)
      out[q.id] =
        a.status === 'task_dependent' ? { ...a, note: a.note?.trim() } : a
    }
    const meta = Object.fromEntries(
      catalog.questionnaire.map((g) => [
        g.dimension,
        { user_confirmed: confirmed },
      ]),
    )
    return {
      scenario_id: scenarioId,
      profile_id: participant.trim(),
      profile: { answers: out, dimension_meta: meta },
      ...(mode === 'participant'
        ? (() => {
            if (!bgComplete(background)) throw new Error('请先完成背景信息。')
            return {
              background: { ...background, major: background.major.trim() },
            }
          })()
        : {}),
      efforts,
      effort_source: 'participant',
      duration_overrides: overrides,
      deadline_overrides: deadlineOverrides,
    }
  }
  async function inspect() {
    const revision = inputRevision.current
    setBusy(true)
    setError('')
    try {
      const p = await api<Preview>('preview', payload())
      if (revision === inputRevision.current) {
        setPreview(p)
        setStep(2)
      }
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }
  async function generate() {
    if (!preview) return
    setBusy(true)
    setError('')
    selectionRevision.current++
    try {
      // Retain the request ID when a network response is lost; retry cannot double-charge.
      if (!pendingStart.current)
        pendingStart.current = {
          payload: {
            ...payload(),
            preview_hash: preview.preview_hash,
            request_id: crypto.randomUUID(),
          },
        }
      const created = await api<Run>('runs', pendingStart.current.payload)
      setRun(created)
      setStep(3)
      pendingStart.current = null
      setHistory(await api<RunSummary[]>('runs'))
    } catch (e) {
      setError((e as Error).message + '。可刷新记录后重试。')
    } finally {
      setBusy(false)
    }
  }
  async function startForParticipant() {
    setBusy(true)
    setError('')
    try {
      const finished = profileTiming.finished || new Date().toISOString()
      const body = {
        ...payload(),
        ...(profileTiming.started
          ? {
              timing: {
                profile_started_at: profileTiming.started,
                profile_finished_at: finished,
              },
            }
          : {}),
      }
      const p = await api<Preview>('preview', body)
      setProfileTiming({ ...profileTiming, finished })
      const created = await api<Run>('runs', {
        ...body,
        preview_hash: p.preview_hash,
        request_id: crypto.randomUUID(),
      })
      setRun(created)
      setEvalRunId(created.id)
      setStep(2)
      setHistory(await api<RunSummary[]>('runs'))
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }
  function resetParticipant() {
    setEvalRunId(null)
    setRun(null)
    setPreview(null)
    setParticipant('')
    setAnswers({})
    setValues({})
    setDurations({})
    setDeadlines({})
    setConfirmed(false)
    setDim(0)
    setStep(0)
    setConfirmReset(false)
    setBackground(EMPTY_BG)
    setBgPage(true)
    setIntroPage(true)
    setProfileTiming({})
    store(FORM_KEY, null)
  }
  function nextTaskSet() {
    // Same participant, another task set: keep background and Profile, clear the task side.
    setEvalRunId(null)
    setRun(null)
    setPreview(null)
    setScenarioId('')
    setValues({})
    setDurations({})
    setDeadlines({})
    setBgPage(false)
    setStep(0)
    setConfirmNextSet(false)
  }
  async function saveNotes() {
    if (!run) return
    setNotesState('正在保存')
    try {
      const updated = await api<Run>('runs/' + run.id + '/notes', notes)
      setRun(updated)
      setNotesState('已保存')
    } catch (e) {
      setNotesState('保存失败：' + (e as Error).message)
    }
  }
  async function selectRun(id: string) {
    if (!id) return
    const revision = ++selectionRevision.current
    setBusy(true)
    setError('')
    try {
      const r = await api<Run>('runs/' + id)
      if (revision === selectionRevision.current) {
        setRun(r)
        setStep(3)
      }
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }
  async function refreshHistory() {
    setError('')
    try {
      setHistory(await api<RunSummary[]>('runs'))
      if (run) await selectRun(run.id)
    } catch (e) {
      setError((e as Error).message)
    }
  }
  function answered(q: Question) {
    const a = answers[q.id]
    if (q.id === '1b') return true
    if (q.id === '4b' && !shows4b) return true
    return !!a && (a.status !== 'task_dependent' || !!a.note?.trim())
  }
  function renderQuestion(q: Question) {
    const a = answers[q.id]
    const selected = a?.status === 'explicit' ? a.value : undefined
    return (
      <div key={q.id} className="space-y-3">
        <p className="text-sm leading-6 text-slate-700">
          {q.text.replace('（多选）', '').replace('（多选，可跳过）', '')}
          {q.multi && (
            <span className="ml-2 text-xs text-slate-400">
              可多选{q.id === '1b' ? '，可跳过' : ''}
            </span>
          )}
        </p>
        <div className="flex flex-wrap gap-2">
          {q.options.map((o) => {
            const on = q.multi
              ? Array.isArray(selected) && selected.includes(o.value)
              : selected === o.value
            return (
              <button
                key={o.value}
                type="button"
                disabled={busy}
                aria-pressed={on}
                className={option(on)}
                onClick={() => {
                  if (!q.multi)
                    return setAnswer(q.id, {
                      status: 'explicit',
                      value: o.value,
                    })
                  const current = Array.isArray(selected) ? selected : []
                  const next = on
                    ? current.filter((v) => v !== o.value)
                    : [...current, o.value]
                  setAnswer(
                    q.id,
                    next.length ? { status: 'explicit', value: next } : null,
                  )
                }}
              >
                {o.label}
              </button>
            )
          })}
        </div>
        <div className="flex flex-wrap gap-4">
          <button
            type="button"
            disabled={busy}
            aria-pressed={a?.status === 'task_dependent'}
            className={textOption(a?.status === 'task_dependent')}
            onClick={() =>
              setAnswer(q.id, { status: 'task_dependent', note: '' })
            }
          >
            看任务而定
          </button>
          <button
            type="button"
            disabled={busy}
            aria-pressed={a?.status === 'no_preference'}
            className={textOption(a?.status === 'no_preference')}
            onClick={() => setAnswer(q.id, { status: 'no_preference' })}
          >
            没有固定偏好
          </button>
        </div>
        {a?.status === 'task_dependent' && (
          <input
            className={inputClass}
            aria-label={q.id + ' 说明'}
            placeholder="什么任务怎样安排"
            disabled={busy}
            value={a.note || ''}
            onChange={(e) =>
              setAnswer(q.id, {
                status: 'task_dependent',
                note: e.target.value,
              })
            }
          />
        )}
        {q.id === '4b' && a?.status === 'explicit' && a.value === '20plus' && (
          <label className="flex items-center gap-2 text-sm text-slate-500">
            具体分钟数
            <input
              className={inputClass + ' !w-24'}
              type="number"
              min={20}
              max={120}
              placeholder="20"
              disabled={busy}
              value={a.custom_minutes ?? ''}
              onChange={(e) =>
                setAnswer(q.id, {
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
  const steps =
    mode === 'participant'
      ? ['任务', 'Profile', '评估']
      : ['任务', 'Profile', '核对', '结果']
  const tasksReady =
    !!scenario && scenario.tasks.every((t) => values[t.task_id])
  const groups = catalog?.questionnaire || []
  const group = groups[dim]
  const groupDone = (g: Group) => g.questions.every(answered)
  return (
    <main className="min-h-screen bg-[#FAFAFC] text-slate-800 [color-scheme:light]">
      <header className="border-b border-slate-200/80 bg-white">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-4 px-6 py-4">
          <div className="flex flex-wrap items-center gap-4">
            <p className="text-base font-semibold text-slate-800">
              HumanOS{' '}
              <span className="font-normal text-slate-400">Study 1</span>
            </p>
            <div
              className="flex rounded-full border border-slate-200 p-0.5 text-xs"
              role="group"
              aria-label="视图"
            >
              {(['sessions', 'tool'] as const).map((v) => (
                <button
                  key={v}
                  type="button"
                  aria-pressed={view === v}
                  onClick={() => setView(v)}
                  className={
                    'rounded-full px-3 py-1 ' +
                    (view === v
                      ? `${V.bg} ${V.text} font-medium`
                      : 'text-slate-500')
                  }
                >
                  {v === 'sessions' ? '参与者会话' : '记录与试生成'}
                </button>
              ))}
            </div>
          </div>
          <nav
            className={
              'items-center gap-1 text-sm ' +
              (view === 'sessions' ? 'hidden' : 'flex')
            }
            aria-label="步骤"
          >
            {(mode === 'participant'
              ? [
                  {
                    key: 'intro',
                    label: '介绍',
                    active: introPage && bgPage && !evalRunId,
                    enabled: !evalRunId,
                    go: () => {
                      setIntroPage(true)
                      setBgPage(true)
                    },
                  },
                  {
                    key: 'bg',
                    label: '背景',
                    active: !introPage && bgPage && !evalRunId,
                    enabled: !evalRunId && !introPage,
                    go: () => setBgPage(true),
                  },
                  ...steps.map((name, i) => ({
                    key: name,
                    label: name,
                    active: !(bgPage && !evalRunId) && step === i,
                    enabled: evalRunId
                      ? i === 2
                      : i <= 1 && bgComplete(background),
                    go: () => {
                      setBgPage(false)
                      setStep(i)
                    },
                  })),
                ]
              : steps.map((name, i) => ({
                  key: name,
                  label: name,
                  active: step === i,
                  enabled:
                    i <= 1 ||
                    (i === 2 && !!preview) ||
                    (i === 3 && (!!run || history.length > 0)),
                  go: () => setStep(i),
                }))
            ).map((item, i) => (
              <button
                key={item.key}
                type="button"
                disabled={!item.enabled}
                onClick={item.go}
                className={
                  'rounded-full px-3.5 py-1.5 disabled:cursor-not-allowed disabled:opacity-40 ' +
                  (item.active
                    ? `${V.bg} ${V.text} font-medium`
                    : 'text-slate-500 hover:text-slate-700')
                }
              >
                {i + 1} {item.label}
              </button>
            ))}
          </nav>
        </div>
      </header>
      {view === 'sessions' && (
        <div className="mx-auto max-w-6xl px-6 py-8">
          <SessionsConsole
            onOpenRun={(id) => {
              setView('tool')
              void selectRun(id)
            }}
          />
        </div>
      )}
      <div
        className={
          'mx-auto max-w-6xl space-y-5 px-6 py-8 ' +
          (view === 'sessions' ? 'hidden' : '')
        }
      >
        {error && (
          <div
            role="alert"
            className="rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-700"
          >
            {error}
            {!catalog && (
              <button
                className={ghostButton + ' ml-4'}
                onClick={() => void load()}
              >
                重新加载
              </button>
            )}
          </div>
        )}
        {loading && (
          <p role="status" className="text-sm text-slate-500">
            正在读取
          </p>
        )}
        {catalog &&
          mode === 'participant' &&
          bgPage &&
          introPage &&
          !evalRunId && (
            <section className={card + ' mx-auto max-w-2xl space-y-5'}>
              <h2 className="text-xl font-semibold leading-snug">
                如果这就是你的一天，你会怎样安排？
              </h2>
              <p className="text-[15px] leading-7 text-slate-600">
                我们想了解，不同的学习计划是否符合人们各自的工作习惯。
              </p>
              <p className="text-[15px] leading-7 text-slate-600">
                接下来，请你想象：你需要在给定的一天内完成一组课程学习任务。请把它理解为一门你熟悉的课程。任务内容、预计用时、优先级和截止时间由研究设定；材料彼此独立，没有必须先阅读、才能做题等先后依赖。
              </p>
              <p className="text-[15px] leading-7 text-slate-600">
                你将体验两个情境：一个可用时间较充足，另一个可用时间较紧。请分别代入，只考虑页面给出的时间条件，不需要加入自己的真实日程。
              </p>
              <div className="text-[15px] leading-7 text-slate-600">
                <p>你需要：</p>
                <ul className="mt-1 list-disc space-y-1 pl-5">
                  <li>
                    根据自己的情况，填写每项任务所需的脑力投入及平时的工作方式。
                  </li>
                  <li>查看并评价四份匿名计划。</li>
                  <li>选择更愿意采用的计划，并简单说明原因。</li>
                </ul>
              </div>
              <div className="pt-2">
                <button
                  className={primaryButton}
                  onClick={() => {
                    setIntroPage(false)
                    window.scrollTo({ top: 0 })
                  }}
                >
                  开始体验
                </button>
              </div>
            </section>
          )}
        {catalog &&
          mode === 'participant' &&
          bgPage &&
          !introPage &&
          !evalRunId && (
            <section className={card + ' space-y-7'}>
              <div>
                <h2 className="text-lg font-semibold">背景信息</h2>
                <p className="mt-1 text-sm text-slate-500">
                  这些信息只用于描述参与者的整体情况，不会用来生成计划。
                </p>
              </div>
              <div className="space-y-2.5">
                <p className="text-sm font-medium text-slate-800">
                  1. 目前的学历阶段
                </p>
                <div className="flex flex-wrap gap-2">
                  {BG_STAGES.map((v) => (
                    <button
                      key={v}
                      type="button"
                      aria-pressed={background.stage === v}
                      className={option(background.stage === v)}
                      onClick={() => setBackground({ ...background, stage: v })}
                    >
                      {v}
                    </button>
                  ))}
                </div>
              </div>
              <label className="block max-w-md space-y-2.5">
                <span className="text-sm font-medium text-slate-800">
                  2. 专业方向
                </span>
                <input
                  className={inputClass}
                  placeholder="例如 工业设计、计算机科学"
                  maxLength={80}
                  value={background.major}
                  onChange={(e) =>
                    setBackground({ ...background, major: e.target.value })
                  }
                />
              </label>
              <div className="space-y-2.5">
                <p className="text-sm font-medium text-slate-800">
                  3. 平时做学习计划的频率
                </p>
                <div className="flex flex-wrap gap-2">
                  {BG_FREQ.map((v) => (
                    <button
                      key={v}
                      type="button"
                      aria-pressed={background.frequency === v}
                      className={option(background.frequency === v)}
                      onClick={() =>
                        setBackground({ ...background, frequency: v })
                      }
                    >
                      {v}
                    </button>
                  ))}
                </div>
              </div>
              <div className="space-y-2.5">
                <p className="text-sm font-medium text-slate-800">
                  4. 平时如何做计划
                  <span className="ml-2 text-xs font-normal text-slate-400">
                    可多选
                  </span>
                </p>
                <div className="flex flex-wrap gap-2">
                  {BG_METHODS.map((v) => {
                    const on = background.methods.includes(v)
                    return (
                      <button
                        key={v}
                        type="button"
                        aria-pressed={on}
                        className={option(on)}
                        onClick={() =>
                          setBackground({
                            ...background,
                            methods: on
                              ? background.methods.filter((x) => x !== v)
                              : [
                                  ...background.methods.filter(
                                    (x) => x !== BG_NONE,
                                  ),
                                  v,
                                ],
                          })
                        }
                      >
                        {v}
                      </button>
                    )
                  })}
                  <button
                    type="button"
                    aria-pressed={background.methods.includes(BG_NONE)}
                    className={option(background.methods.includes(BG_NONE))}
                    onClick={() =>
                      setBackground({
                        ...background,
                        methods: background.methods.includes(BG_NONE)
                          ? []
                          : [BG_NONE],
                      })
                    }
                  >
                    {BG_NONE}
                  </button>
                </div>
              </div>
              <div className="flex justify-end">
                <button
                  className={primaryButton}
                  disabled={!bgComplete(background)}
                  onClick={() => {
                    setBgPage(false)
                    setStep(0)
                  }}
                >
                  下一步
                </button>
              </div>
            </section>
          )}
        {catalog &&
          !(mode === 'participant' && bgPage && !evalRunId) &&
          step === 0 && (
            <section className={card}>
              <div className="flex flex-wrap items-center justify-between gap-4">
                <h2 className="text-lg font-semibold">今天的任务</h2>
                <div className="w-full max-w-sm">
                  <ChoicePicker
                    label="任务素材"
                    placeholder="选择任务素材"
                    disabled={busy}
                    value={scenarioId}
                    options={catalog.scenarios.map((s) => ({
                      value: s.scenario_id,
                      label: `${s.scenario_id} ${s.title}（${s.constraint_condition}）`,
                    }))}
                    onChange={(id) => {
                      invalidate()
                      setScenarioId(id)
                      setValues({})
                      setDurations({})
                      setDeadlines({})
                    }}
                  />
                </div>
              </div>
              {scenario && (
                <ul className="mt-6 divide-y divide-slate-100">
                  {scenario.tasks.map((t) => (
                    <li
                      key={t.task_id}
                      className="grid gap-4 py-4 md:grid-cols-[1fr_auto] md:items-center"
                    >
                      <div className="min-w-0">
                        <p className="font-medium">
                          {t.title}
                          <span className="ml-2 rounded-md bg-slate-100 px-1.5 py-0.5 text-xs font-normal text-slate-500">
                            优先级{t.priority}
                          </span>
                        </p>
                        <p className="mt-1 text-xs leading-5 text-slate-500">
                          {t.deliverable}
                        </p>
                        {mode === 'participant' ? (
                          <p className="mt-2 text-xs text-slate-500">
                            {durations[t.task_id] ?? t.estimated_minutes} 分钟，
                            {deadlines[t.task_id] ?? t.deadline} 前完成
                          </p>
                        ) : (
                          <div className="mt-3 flex flex-wrap items-center gap-3 text-xs text-slate-500">
                            <label className="flex items-center gap-1.5">
                              截止
                              <input
                                aria-label={t.title + '截止时间'}
                                className={inputClass + ' !w-28 !py-1'}
                                type="time"
                                step="60"
                                min={t.earliest_start}
                                max="23:59"
                                disabled={busy}
                                value={deadlines[t.task_id] ?? t.deadline}
                                onChange={(e) => {
                                  invalidate()
                                  setDeadlines({
                                    ...deadlines,
                                    [t.task_id]: e.target.value,
                                  })
                                }}
                              />
                            </label>
                            <label className="flex items-center gap-1.5">
                              <input
                                aria-label={t.title + '时长'}
                                className={inputClass + ' !w-20 !py-1'}
                                type="number"
                                step="1"
                                min={t.minimum_chunk_minutes}
                                max={1440}
                                disabled={busy}
                                value={
                                  durations[t.task_id] ?? t.estimated_minutes
                                }
                                onChange={(e) => {
                                  invalidate()
                                  setDurations({
                                    ...durations,
                                    [t.task_id]: e.target.value,
                                  })
                                }}
                              />
                              分钟
                            </label>
                          </div>
                        )}
                      </div>
                      <div>
                        <p className="mb-2 text-xs text-slate-400">
                          需要投入多少脑力
                        </p>
                        <div
                          className="flex gap-1"
                          role="group"
                          aria-label={t.title + '脑力投入'}
                        >
                          {effortLabels.map((label, i) => (
                            <button
                              key={i}
                              type="button"
                              title={label}
                              disabled={busy}
                              aria-pressed={values[t.task_id] === i + 1}
                              className={
                                option(values[t.task_id] === i + 1) +
                                ' !px-0 w-9 text-center'
                              }
                              onClick={() => {
                                invalidate()
                                setValues({ ...values, [t.task_id]: i + 1 })
                              }}
                            >
                              {i + 1}
                            </button>
                          ))}
                        </div>
                        <p className="mt-1.5 h-4 text-xs text-slate-400">
                          {values[t.task_id]
                            ? effortLabels[values[t.task_id] - 1]
                            : '1 很少，5 很多'}
                        </p>
                      </div>
                    </li>
                  ))}
                </ul>
              )}
              <div className="mt-6 flex justify-end">
                <button
                  className={primaryButton}
                  disabled={!tasksReady}
                  onClick={() => setStep(1)}
                >
                  下一步
                </button>
              </div>
            </section>
          )}
        {catalog &&
          !(mode === 'participant' && bgPage && !evalRunId) &&
          step === 1 &&
          group && (
            <div className="grid gap-5 md:grid-cols-[220px_1fr]">
              <aside className="space-y-4">
                <label className="block text-xs text-slate-500">
                  参与者编号
                  <input
                    className={inputClass + ' mt-1.5'}
                    placeholder="P01"
                    disabled={busy}
                    value={participant}
                    onChange={(e) => {
                      invalidate()
                      setParticipant(e.target.value)
                    }}
                  />
                </label>
                <ol className="space-y-1">
                  {groups.map((g, i) => (
                    <li key={g.dimension}>
                      <button
                        type="button"
                        onClick={() => setDim(i)}
                        className={
                          'flex w-full items-center justify-between rounded-lg px-3 py-2 text-left text-sm ' +
                          (dim === i
                            ? `${V.bg} ${V.text} font-medium`
                            : 'text-slate-600 hover:bg-slate-100/70')
                        }
                      >
                        <span>
                          <span className="mr-2 text-slate-400">
                            {g.dimension}
                          </span>
                          {g.name}
                        </span>
                        {groupDone(g) && <span className={T.text}>✓</span>}
                      </button>
                    </li>
                  ))}
                </ol>
              </aside>
              <section className={card}>
                <p className="text-xs text-slate-400">
                  {group.dimension}，{dim + 1} / {groups.length}
                </p>
                <h2 className="mt-1 text-lg font-semibold">{group.name}</h2>
                <div className="mt-6 space-y-8">
                  {group.questions
                    .filter((q) => q.id !== '4b' || shows4b)
                    .map(renderQuestion)}
                </div>
                {dim === groups.length - 1 && (
                  <label className="mt-8 flex items-center gap-2 text-sm text-slate-600">
                    <input
                      type="checkbox"
                      className="h-4 w-4 accent-[#6E62C2]"
                      disabled={busy}
                      checked={confirmed}
                      onChange={(e) => {
                        invalidate()
                        setConfirmed(e.target.checked)
                      }}
                    />
                    参与者已确认以上回答
                  </label>
                )}
                <div className="mt-8 flex justify-between">
                  <button
                    className={ghostButton}
                    onClick={() => (dim ? setDim(dim - 1) : setStep(0))}
                  >
                    上一步
                  </button>
                  {dim < groups.length - 1 ? (
                    <button
                      className={primaryButton}
                      disabled={!groupDone(group)}
                      onClick={() => setDim(dim + 1)}
                    >
                      下一项
                    </button>
                  ) : (
                    <button
                      className={primaryButton}
                      disabled={busy || !groups.every(groupDone)}
                      onClick={() =>
                        void (mode === 'participant'
                          ? startForParticipant()
                          : inspect())
                      }
                    >
                      {mode === 'participant'
                        ? busy
                          ? '正在提交'
                          : '生成四份计划'
                        : busy
                          ? '正在检查'
                          : '完成并核对'}
                    </button>
                  )}
                </div>
              </section>
            </div>
          )}
        {catalog && mode === 'researcher' && step === 2 && preview && (
          <section className={card}>
            <h2 className="text-lg font-semibold">核对</h2>
            <div
              className={
                'mt-4 rounded-xl border p-4 text-sm ' +
                (preview.precheck.can_attempt
                  ? `${T.bg} ${T.border} ${T.text}`
                  : 'border-amber-200 bg-amber-50 text-amber-800')
              }
            >
              <p>
                {preview.profile_id}，{preview.scenario_title}。任务共{' '}
                {preview.precheck.work_minutes} 分钟，可用{' '}
                {preview.precheck.net_available_minutes} 分钟。
              </p>
              {preview.precheck.issues.map((x) => (
                <p className="mt-2" key={x}>
                  {x}
                </p>
              ))}
            </div>
            {preview.profile && (
              <div className="mt-5">
                <ProfileTable record={preview.profile} />
              </div>
            )}
            <details className="mt-5">
              <summary className="cursor-pointer text-sm text-slate-500">
                查看四个条件的提示词
              </summary>
              <div className="mt-3 grid gap-3 md:grid-cols-2">
                {preview.conditions.map((c, i) => (
                  <details
                    key={c.id}
                    className="rounded-xl border border-slate-200 p-4"
                  >
                    <summary className="cursor-pointer text-sm">
                      {i + 1} {c.label}
                    </summary>
                    <div className="mt-3">
                      <Json
                        value={{
                          model: preview.model,
                          ...preview.parameters,
                          messages: c.messages,
                        }}
                      />
                    </div>
                  </details>
                ))}
              </div>
            </details>
            <div className="mt-6 flex justify-between">
              <button className={ghostButton} onClick={() => setStep(1)}>
                修改 Profile
              </button>
              <button
                className={primaryButton}
                disabled={busy || active || !preview.precheck.can_attempt}
                onClick={() => void generate()}
              >
                {active ? '正在生成' : '生成四份计划'}
              </button>
            </div>
          </section>
        )}
        {catalog && mode === 'researcher' && step === 3 && (
          <section className={card}>
            <div className="flex flex-wrap items-center justify-between gap-3">
              <h2 className="text-lg font-semibold">结果</h2>
              <div className="flex min-w-0 max-w-full flex-wrap gap-2">
                <ChoicePicker
                  label="历史记录"
                  className="max-w-full sm:!w-[22rem]"
                  value={run?.id || ''}
                  placeholder="历史记录"
                  disabled={busy || !history.length}
                  options={history.map((h) => ({
                    value: h.id,
                    label: `${h.created_at.slice(5, 16).replace('T', ' ')} ${h.profile_id} ${h.scenario_id} ${stateNames[h.status] || h.status}`,
                  }))}
                  onChange={(id) => void selectRun(id)}
                />
                <button
                  className={ghostButton}
                  disabled={busy}
                  onClick={() => void refreshHistory()}
                >
                  刷新
                </button>
                {run && (
                  <button
                    className={ghostButton}
                    onClick={() => exportRun(run)}
                  >
                    导出
                  </button>
                )}
              </div>
            </div>
            {run && (
              <>
                <p className="mt-4 text-sm text-slate-500">
                  {run.profile_id}，{run.preview.scenario_title}，
                  {stateNames[run.status] || run.status}
                </p>
                <div className="mt-5 grid items-start gap-4 lg:grid-cols-2 xl:grid-cols-4">
                  {run.results.map((r, i) => (
                    <article
                      key={r.id}
                      className="min-w-0 rounded-xl border border-slate-200"
                    >
                      <div className="flex items-baseline justify-between gap-2 border-b border-slate-100 px-4 py-3">
                        <h3 className="text-sm font-semibold">
                          {i + 1} {r.label}
                        </h3>
                        <span
                          className={
                            'text-xs ' +
                            (r.status === 'valid'
                              ? T.text
                              : ['error', 'invalid', 'interrupted'].includes(
                                    r.status,
                                  )
                                ? 'text-red-600'
                                : 'text-slate-400')
                          }
                          role="status"
                        >
                          {stateNames[r.status] || r.status}
                        </span>
                      </div>
                      <div className="space-y-2 p-4">
                        {r.error && (
                          <p className="text-sm text-red-600">{r.error}</p>
                        )}
                        {r.first_round_status && (
                          <p className="text-xs text-amber-700">
                            初次生成未通过；按规定自动重新启动一次后结果为“
                            {stateNames[r.status] || r.status}
                            ”。初次失败记录保留。
                          </p>
                        )}
                        {['invalid', 'error'].includes(r.status) &&
                          (r.previous_rounds || []).length >= 1 && (
                            <p className="text-xs text-slate-500">
                              已按预先规定重新启动过一次，不再重新生成。
                            </p>
                          )}
                        {['invalid', 'error'].includes(r.status) &&
                          (r.previous_rounds || []).length < 1 &&
                          !run.evaluation &&
                          !active && (
                            <button
                              className="rounded-lg border border-slate-200 px-3 py-1.5 text-xs text-slate-600 hover:border-slate-300 disabled:opacity-50"
                              disabled={regenerating}
                              onClick={() => void regenerate(r.id)}
                            >
                              只重新生成这个条件
                            </button>
                          )}

                        {r.final &&
                          [
                            ...r.final.blocks.map((b) => ({
                              ...b,
                              kind: 'work' as const,
                            })),
                            ...(r.final.breaks || []).map((b) => ({
                              ...b,
                              kind: 'break' as const,
                              title: '休息',
                            })),
                          ]
                            .sort((x, y) =>
                              x.start_at.localeCompare(y.start_at),
                            )
                            .map((b, j) => (
                              <div
                                key={j}
                                className={
                                  'rounded-lg px-3 py-2 ' +
                                  (b.kind === 'work'
                                    ? `${V.bg}`
                                    : `${T.bg} py-1.5`)
                                }
                              >
                                <p
                                  className={
                                    'text-xs ' +
                                    (b.kind === 'work' ? V.text : T.text)
                                  }
                                >
                                  {clock(
                                    b.start_at,
                                    run.preview.common.timezone,
                                  )}{' '}
                                  到{' '}
                                  {clock(b.end_at, run.preview.common.timezone)}
                                  <span className="ml-1 text-slate-400">
                                    {b.minutes} 分钟
                                  </span>
                                </p>
                                <p className="mt-0.5 text-sm">{b.title}</p>
                              </div>
                            ))}
                        {r.explanation && (
                          <div className="pt-2 text-xs leading-5 text-slate-500">
                            <p className="text-[11px] text-slate-400">
                              模型生成说明，可能与实际计划不一致；安排事实以时间表和程序核验为准。
                            </p>
                            <p className="whitespace-pre-wrap">
                              {r.explanation}
                            </p>
                          </div>
                        )}
                        {r.profile_match && (
                          <div className="space-y-1 rounded-lg bg-slate-50 p-2.5 text-xs leading-5 text-slate-600">
                            <p className="font-medium text-slate-700">
                              Profile 匹配（仅研究者可见）
                            </p>
                            <p>
                              偏好块长：{r.profile_match.p3_preference || '无'}
                              ；最长连续 {r.profile_match.longest_minutes} 分钟
                            </p>
                            <p>
                              长于通常偏好：
                              {r.profile_match.over_max
                                .map((x) => `${x.title} ${x.minutes} 分钟`)
                                .join('、') ||
                                (r.profile_match.p3_preference
                                  ? '无'
                                  : '不判断')}
                            </p>
                            <p>
                              短于下限：
                              {r.profile_match.under_min
                                .map((x) => `${x.title} ${x.minutes} 分钟`)
                                .join('、') || '无'}
                            </p>
                            <p>
                              长任务（偏好
                              {r.profile_match.long_task_preference || '无'}）：
                              {r.profile_match.long_tasks
                                .map(
                                  (t) =>
                                    `${t.title} ${t.minutes} 分钟${t.separated ? `，拆成 ${t.segments} 段，${SEPARATION[t.separation || ''] || ''}` : '，没有拆开'}`,
                                )
                                .join('、') || '无'}
                            </p>
                            <p>
                              程序核验：显式休息{' '}
                              {r.profile_match.break_count ?? 0}{' '}
                              次；拆成多段的任务：
                              {(r.profile_match.split_tasks || [])
                                .map(
                                  (t) =>
                                    `${t.title} ${t.segments} 段，${SEPARATION[t.separation || ''] || ''}`,
                                )
                                .join('、') || '无'}
                            </p>
                            <p>
                              理由提到取舍：
                              {r.profile_match.explanation_mentions_tradeoff
                                ? `是（${r.profile_match.tradeoff_words.join('、')}）`
                                : '否'}
                            </p>
                          </div>
                        )}
                        {r.attempts.map((a) => (
                          <details key={a.number} className="pt-1">
                            <summary className="cursor-pointer text-xs text-slate-400">
                              第 {a.number} 次，
                              {stateNames[a.status] || a.status}
                            </summary>
                            <div className="mt-2 space-y-2">
                              {a.validation && !a.validation.valid && (
                                <p className="text-xs leading-5 text-red-600">
                                  {a.validation.violations.join('；')}
                                </p>
                              )}
                              <Json value={a.request || a.messages} />
                              <pre className="max-h-60 overflow-auto whitespace-pre-wrap break-words rounded bg-slate-50 p-3 text-xs">
                                {a.raw_content ||
                                  a.error ||
                                  (a.status === 'calling'
                                    ? '等待模型响应'
                                    : '模型返回空内容')}
                              </pre>
                            </div>
                          </details>
                        ))}
                      </div>
                    </article>
                  ))}
                </div>
              </>
            )}
          </section>
        )}
        {catalog && mode === 'researcher' && step === 3 && run && (
          <section className={card + ' space-y-5'}>
            <h2 className="text-lg font-semibold">参与者评价与研究者记录</h2>
            <p className="text-sm text-slate-500">
              背景：
              {run.input?.background
                ? `${run.input.background.stage}，${run.input.background.major}，做计划${run.input.background.frequency}，方式：${run.input.background.methods.join('、')}`
                : '未填写'}
            </p>
            {run.evaluation ? (
              <div className="space-y-3 text-sm">
                <p className="text-slate-500">
                  评估
                  {run.evaluation.status === 'submitted' ? '已提交' : '填写中'}
                  ；
                  {Object.entries(run.evaluation.mapping)
                    .map(
                      ([l, c]) =>
                        `${l} = ${run.results.find((r) => r.id === c)?.label}`,
                    )
                    .join('，')}
                </p>
                <div className="overflow-x-auto">
                  <table className="w-full min-w-[560px] text-left text-sm">
                    <thead className="text-slate-500">
                      <tr>
                        <th className="p-2 font-medium">题目</th>
                        {['A', 'B', 'C', 'D'].map((l) => (
                          <th key={l} className="p-2 font-medium">
                            {l}
                          </th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {[
                        ['fit', '整体契合度'],
                        ['exec', '感知可执行性'],
                        ['P1', 'P1'],
                        ['P2', 'P2'],
                        ['P3', 'P3'],
                        ['P4', 'P4'],
                        ['P5', 'P5'],
                      ].map(([k, name]) => (
                        <tr key={k} className="border-t border-slate-100">
                          <td className="p-2">{name}</td>
                          {['A', 'B', 'C', 'D'].map((l) => {
                            const v = run.evaluation?.ratings[l]?.[k]
                            return (
                              <td key={l} className="p-2">
                                {v === undefined
                                  ? '未答'
                                  : v === 'na'
                                    ? '无法判断'
                                    : v}
                              </td>
                            )
                          })}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                <p>
                  选择：
                  {run.evaluation.choice === 'none'
                    ? '无明显偏好'
                    : run.evaluation.choice || '未选'}
                  ；原因：{run.evaluation.choice_reason || '未填'}
                </p>
                <p>开放反馈：{run.evaluation.feedback || '未填'}</p>
              </div>
            ) : (
              <p className="text-sm text-slate-500">
                这条记录还没有参与者评估。
              </p>
            )}
            {shortBreakPlans(run).length > 0 && (
              <p className="rounded-lg bg-[#F4F2FB] px-3 py-2 text-xs leading-5 text-[#5B4FB0]">
                建议追问（P3）：{shortBreakPlans(run).join('、')}{' '}
                中，同一任务的几段之间只隔着短休息或空档。可以问：“这种中间休息几分钟、再继续同一任务的安排，符合你说的‘分开安排’吗？”
              </p>
            )}
            <div className="grid gap-4 md:grid-cols-2">
              <label className="block space-y-1.5 text-sm">
                <span className="text-slate-600">访谈记录</span>
                <textarea
                  className={inputClass}
                  rows={6}
                  value={notes.interview}
                  onChange={(e) =>
                    setNotes({ ...notes, interview: e.target.value })
                  }
                />
              </label>
              <label className="block space-y-1.5 text-sm">
                <span className="text-slate-600">过程问题</span>
                <textarea
                  className={inputClass}
                  rows={6}
                  value={notes.issues}
                  onChange={(e) =>
                    setNotes({ ...notes, issues: e.target.value })
                  }
                />
              </label>
            </div>
            <div className="flex flex-wrap items-center gap-4 text-sm">
              <label className="flex items-center gap-2 text-slate-600">
                <input
                  type="checkbox"
                  className="h-4 w-4 accent-[#6E62C2]"
                  checked={notes.regenerated}
                  onChange={(e) =>
                    setNotes({ ...notes, regenerated: e.target.checked })
                  }
                />
                这条记录之后重新生成过
              </label>
              {notes.regenerated && (
                <input
                  className={inputClass + ' !w-80'}
                  placeholder="重新生成的原因"
                  value={notes.regenerate_reason}
                  onChange={(e) =>
                    setNotes({ ...notes, regenerate_reason: e.target.value })
                  }
                />
              )}
              <button
                className={primaryButton}
                onClick={() => void saveNotes()}
              >
                保存研究者记录
              </button>
              <span className="text-xs text-slate-400">{notesState}</span>
            </div>
          </section>
        )}
        {catalog && mode === 'participant' && step === 2 && evalRunId && (
          <div className="space-y-5">
            {!run ||
            run.id !== evalRunId ||
            ['running', 'queued'].includes(run.status) ? (
              <section className={card}>
                <h2 className="text-lg font-semibold">正在生成四份计划</h2>
                <p className="mt-2 text-sm text-slate-500">
                  大约需要半分钟，请稍候。
                </p>
              </section>
            ) : run.status !== 'completed' ? (
              <section className={card}>
                <h2 className="text-lg font-semibold">
                  这套任务的计划暂时无法生成
                </h2>
                <p className="mt-2 text-sm leading-6 text-slate-500">
                  你填写的内容已经保存，不需要重新填写。请联系研究者，告知参与者编号{' '}
                  {participant || run.profile_id}。
                </p>
              </section>
            ) : (
              <ParticipantEval runId={evalRunId} />
            )}
          </div>
        )}
        {catalog && mode === 'participant' && (
          <div className="flex flex-wrap justify-end gap-6 pt-4 text-xs">
            {evalRunId &&
              (confirmNextSet ? (
                <span className="flex items-center gap-3 text-slate-500">
                  保留这位参与者的背景和 Profile，换一套任务集？
                  <button
                    className="text-[#5B4FB0] underline"
                    onClick={nextTaskSet}
                  >
                    确定
                  </button>
                  <button
                    className="text-slate-400 underline"
                    onClick={() => setConfirmNextSet(false)}
                  >
                    取消
                  </button>
                </span>
              ) : (
                <button
                  className="text-slate-400 underline-offset-4 hover:underline"
                  onClick={() => setConfirmNextSet(true)}
                >
                  研究者：同一参与者做下一套任务
                </button>
              ))}
            {confirmReset ? (
              <span className="flex items-center gap-3 text-slate-500">
                清空当前填写，开始下一位参与者？已生成的记录和评分会保留在后台。
                <button
                  className="text-[#5B4FB0] underline"
                  onClick={resetParticipant}
                >
                  确定
                </button>
                <button
                  className="text-slate-400 underline"
                  onClick={() => setConfirmReset(false)}
                >
                  取消
                </button>
              </span>
            ) : (
              <button
                className="text-slate-400 underline-offset-4 hover:underline"
                onClick={() => setConfirmReset(true)}
              >
                研究者：开始下一位参与者
              </button>
            )}
          </div>
        )}
      </div>
    </main>
  )
}
