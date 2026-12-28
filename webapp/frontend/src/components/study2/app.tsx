'use client'
import { Dates, Evening, BlindChoices, Assignments } from './formal'
import { Scale as FitScale } from './questions'
import { useCallback, useEffect, useRef, useState } from 'react'
import { Bootstrap, Protocol } from './types'
import { ProfileForm } from './profile'
import { DateTime } from 'luxon'
import { Calendar } from './calendar'
import { Background, Binding, Instructions } from './prepare'
import { PlanEditor, SetupForm } from './plan'
import {
  CompareForm,
  DailyReview,
  FinalSurvey,
  ProgressForm,
  StateForm,
} from './questions'
import './study2.css'
import { Study2Guide } from './guide'
import { StudyEntry } from './entry'
import { useUnsavedForms } from './unsaved'

async function read<T>(path: string, signal?: AbortSignal): Promise<T> {
  const r = await fetch('/api/study2/' + path, { cache: 'no-store', signal })
  const result = await r.json().catch(() => {
    throw Error('暂时无法读取资料，请稍后刷新核对。')
  })
  if (!r.ok)
    throw Error(
      result.error?.message || result.message || '无法读取，请稍后重试',
    )
  return result.data as T
}

export function Study2App() {
  const unsaved = useUnsavedForms()
  const { captureSubmission, acknowledgeSubmission } = unsaved
  const [data, setData] = useState<Bootstrap | null>(null)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState(false)
  const [tab, setTab] = useState('workspace')
  const [intro, setIntro] = useState(true)
  const [adding, setAdding] = useState(false)
  const [nodeId, setNodeId] = useState('')
  const [editSetup, setEditSetup] = useState(false)

  const [guide, setGuide] = useState(false)
  const inFlight = useRef(false)
  const retryKeys = useRef(new Map<string, string>())
  const exposure = useRef(new Set<string>())
  const reading = useRef<{
    controller: AbortController
    promise: Promise<void>
  } | null>(null)
  const [loadError, setLoadError] = useState('')
  const reload = useCallback(() => {
    if (reading.current) return reading.current.promise
    const controller = new AbortController()
    const timeout = window.setTimeout(() => controller.abort(), 25000)
    const promise = read<Bootstrap>('bootstrap', controller.signal)
      .then((d) => {
        if (reading.current?.controller === controller) {
          setData(d)
          setLoadError('')
        }
      })
      .catch((e) => {
        if (reading.current?.controller !== controller) return
        const message = controller.signal.aborted
          ? '读取超时，请刷新核对。'
          : e.message
        setLoadError(message)
        throw e
      })
      .finally(() => {
        window.clearTimeout(timeout)
        if (reading.current?.controller === controller) reading.current = null
      })
    reading.current = { controller, promise }
    return promise
  }, [])
  const cancelRead = useCallback(() => {
    reading.current?.controller.abort()
    reading.current = null
  }, [])
  useEffect(() => {
    setNodeId(new URLSearchParams(window.location.search).get('node') || '')
    const refresh = () => {
      if (!inFlight.current && !document.hidden) void reload().catch(() => {})
    }
    void reload().catch(() => {})
    document.addEventListener('visibilitychange', refresh)
    return () => {
      document.removeEventListener('visibilitychange', refresh)
      cancelRead()
    }
  }, [reload, cancelRead])
  const waitingForUpdate =
    data?.binding?.status === 'awaiting_message' ||
    data?.days.some((d) =>
      d.jobs.some((j) => ['queued', 'running'].includes(j.status)),
    )
  const pollDelay = waitingForUpdate ? 2000 : data ? 15000 : 5000
  useEffect(() => {
    const id = window.setInterval(() => {
      if (!document.hidden && !inFlight.current && !reading.current)
        void reload().catch(() => {})
    }, pollDelay)
    return () => clearInterval(id)
  }, [reload, pollDelay])
  const mutate = useCallback(
    async (path: string, body: Record<string, unknown>) => {
      if (inFlight.current) return null
      cancelRead()
      inFlight.current = true
      setBusy(true)
      const background = path.endsWith('/exposure')
      if (!background) {
        setError('')
        setNotice('')
      }
      const fingerprint = JSON.stringify([path, body])
      const key = retryKeys.current.get(fingerprint) || crypto.randomUUID()
      retryKeys.current.set(fingerprint, key)
      const submission = background ? null : captureSubmission()
      try {
        const response = await fetch('/api/study2/' + path, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ ...body, idempotency_key: key }),
        })
        const r = await response.json().catch(() => {
          throw Error('暂时无法确认保存结果，请刷新核对后再重试。')
        })
        if (!response.ok) {
          retryKeys.current.delete(fingerprint)
          throw Error(r.error?.message || '操作失败')
        }
        retryKeys.current.delete(fingerprint)
        acknowledgeSubmission(submission)
        if (!background) setNotice('操作已保存。')
        try {
          await reload()
        } catch {
          // The write was acknowledged. Do not report it as failed or invite a duplicate write.
          setError(
            background
              ? '页面暂时未能更新，请点击“刷新核对”。'
              : '操作已保存，但页面暂时未能更新。请点击“刷新核对”，不要重复提交。',
          )
        }
        return r.data as Record<string, unknown>
      } catch (e) {
        setError(e instanceof Error ? e.message : '操作失败，请刷新核对后重试')
        return null
      } finally {
        inFlight.current = false
        setBusy(false)
      }
    },
    [reload, cancelRead, captureSubmission, acknowledgeSubmission],
  )
  const days =
    data?.days.slice().sort((a, b) => a.date.localeCompare(b.date)) || []
  const day = days.at(-1)
  const act = (action: string, body: Record<string, unknown> = {}) =>
    day
      ? mutate(`days/${day.id}/${action}`, {
          ...body,
          expected_revision: day.revision,
        })
      : Promise.resolve(null)
  const pendingState = day?.nodes.find((n) => n.action === 'state')
  const comparison = day?.comparisons.find(
    (c) =>
      !c.submitted_at && !c.excluded_reason && c.base_revision === day.revision,
  )
  const active = day?.plans.find((p) => p.id === day.active_plan_id)
  const candidate = day?.plans
    .filter((p) => p.status === 'candidate' && p.base_revision === day.revision)
    .at(-1)
  const node = day?.nodes.find((n) => n.id === nodeId && n.status === 'pending')
  const enrollment = data?.enrollment
  const running = day?.jobs.some((j) =>
    ['queued', 'running'].includes(j.status),
  )

  const ready = !!enrollment?.profile_draft.confirmed
  const preparation = enrollment?.guided && !enrollment.instructions_at
  const timing = day?.nodes.find((n) => n.request_timing_rating)
  const latestJob = day?.jobs.at(-1)
  const closed = day?.status === 'closed'
  const finished = closed && days.length === enrollment?.protocol.total_days
  const date = enrollment
    ? DateTime.now().setZone(enrollment.timezone).toISODate()
    : null
  const formal = data?.protocol.value.status === 'formal'
  const [fit, setFit] = useState<{ id: string; score: number }>()
  const score = fit && candidate?.id === fit.id ? fit.score : undefined
  const Review = formal ? Evening : DailyReview
  const Options = comparison?.phase ? BlindChoices : CompareForm
  const nextDate = formal
    ? enrollment?.dates?.[days.length]
    : day
      ? DateTime.fromISO(day.date, { zone: day.timezone })
          .plus({ days: 1 })
          .toISODate()
      : null
  const go = (target: string) => {
    if (busy || !unsaved.confirmLeave()) return
    setNodeId('')
    setEditSetup(false)
    setAdding(false)
    setTab(target)
    if (location.search.includes('node='))
      history.replaceState(null, '', location.pathname)
  }
  function currentScreen() {
    if (!data) return 'loading'
    if (data.researcher && tab === 'researcher') return 'researcher'
    if (!enrollment) return intro ? 'intro' : 'consent'
    if (enrollment.status !== 'active') return 'end'
    if (preparation && !enrollment.background) return 'background'
    if (!ready) return 'profile'
    if (formal && !enrollment.dates) return 'dates'
    if (
      tab === 'feishu' ||
      (preparation && data.binding?.status !== 'confirmed')
    )
      return 'feishu'
    if (preparation) return 'instructions'
    if (finished) return 'final'
    if (!day || closed) return 'start'
    if (day.date !== date)
      return day.setup && tab === 'review' ? 'review' : 'expired'
    if (day.morning_done === false) return 'morning'
    if (tab === 'review' && (!formal || day.active_plan_id)) return tab
    if (tab === 'state' && day.can_report_state !== false) return tab
    if (editSetup || !day.setup) return 'setup'
    if (pendingState) return 'question'
    if (timing) return 'timing'
    if (comparison) return 'compare'
    if (running) return 'waiting'
    if (candidate) return 'candidate'
    if (node) return 'progress'
    return active ? 'calendar' : 'generate'
  }
  const screen = currentScreen()
  useEffect(() => {
    if (
      !day ||
      busy ||
      inFlight.current ||
      (screen !== 'question' &&
        screen !== 'compare' &&
        !(formal && screen === 'candidate'))
    )
      return
    const target =
      screen === 'question' && pendingState && !pendingState.displayed_at
        ? { id: pendingState.id, type: 'node' }
        : screen === 'compare' && comparison && !comparison.displayed_at
          ? { id: comparison.id, type: 'comparison' }
          : screen === 'candidate' && candidate && !candidate.displayed_at
            ? { id: candidate.id, type: 'plan' }
            : null
    if (!target || exposure.current.has(target.id)) return
    exposure.current.add(target.id)
    mutate(`days/${day.id}/exposure`, {
      ...target,
      expected_revision: day.revision,
    }).then((r) => {
      if (!r) setError('显示记录未保存，请刷新页面后重试。')
    })
  }, [day, pendingState, comparison, screen, mutate, busy, candidate, formal])
  useEffect(() => {
    document.querySelector('.s2-root')?.scrollTo(0, 0)
    window.scrollTo(0, 0)
  }, [screen])
  const steps = [
    'background',
    'profile',
    ...(formal ? ['dates'] : []),
    'feishu',
    'instructions',
  ]
  const step = steps.indexOf(screen)
  const stop = day?.can_stop_evaluation && (
    <button
      disabled={busy}
      onClick={() => {
        if (unsaved.confirmLeave()) act('comparison-opt-out')
      }}
    >
      今天不再评价建议
    </button>
  )
  const back = (
    <button disabled={busy} onClick={() => go('workspace')}>
      {day && day.date !== date ? '返回' : '返回今日安排'}
    </button>
  )
  return (
    <div
      className="s2-root"
      onChangeCapture={unsaved.onChangeCapture}
      onSubmitCapture={unsaved.onSubmitCapture}
      onClickCapture={unsaved.onClickCapture}
    >
      <header>
        <a href="/app/study2" className="s2-brand">
          HumanOS <span>学习计划</span>
        </a>
        <div className="s2-actions">
          {(formal || enrollment) && (
            <button onClick={() => setGuide(!guide)}>使用指引</button>
          )}
          <a href="/api/auth/signout">退出登录</a>
        </div>
      </header>
      <main
        className={
          ['calendar', 'compare', 'candidate'].includes(screen)
            ? 's2-wide'
            : 's2-narrow'
        }
      >
        <div className="s2-heading">
          <div>
            <p className="s2-eyebrow">
              {step >= 0 && preparation
                ? '参加前 · ' + (step + 1) + ' / ' + steps.length
                : day
                  ? '第 ' + days.length + ' 天 · ' + day.date
                  : '学习安排与日常体验'}
            </p>
            {enrollment && (
              <small>参与编号 {enrollment.participant_code}</small>
            )}
          </div>
          {data?.researcher && (
            <button
              disabled={busy}
              onClick={() =>
                go(tab === 'researcher' ? 'workspace' : 'researcher')
              }
            >
              {tab === 'researcher' ? '返回' : '研究者'}
            </button>
          )}
        </div>
        {(error || loadError) && (
          <div role="alert" className="s2-error">
            {error || loadError}
            <button
              disabled={busy}
              onClick={() =>
                reload()
                  .then(() => setError(''))
                  .catch(() => {})
              }
            >
              刷新核对
            </button>
            <a
              href={
                '/login?callbackUrl=' +
                encodeURIComponent(
                  '/app/study2' +
                    (nodeId ? '?node=' + encodeURIComponent(nodeId) : ''),
                )
              }
            >
              重新登录
            </a>
          </div>
        )}
        {notice && (
          <p role="status" className="s2-success">
            {notice}
          </p>
        )}
        {unsaved.hasChanges && (
          <p className="s2-warning" role="status">
            有尚未保存的输入。请先保存当前表单，再切换页面或日期。
          </p>
        )}
        {!data ? (
          <section className="s2-card" aria-busy={!error && !loadError}>
            {error || loadError
              ? '暂时无法读取页面，请点击上方“刷新核对”重试。'
              : '正在读取你的资料……'}
          </section>
        ) : (
          <>
            {screen === 'researcher' && data.researcher_protocol && (
              <Researcher
                initial={data.researcher_protocol.value}
                revision={data.researcher_protocol.revision}
                busy={busy}
                mutate={mutate}
              />
            )}
            {(screen === 'intro' || screen === 'consent') && (
              <StudyEntry
                protocol={data.protocol.value}
                researcher={data.researcher}
                intro={intro}
                readConsent={() => setIntro(false)}
                busy={busy}
                enroll={(body) =>
                  mutate('enrollments', { ...body, guided: true })
                }
              />
            )}
            {enrollment && (
              <>
                {screen === 'end' && (
                  <section className="s2-card">
                    <h2>
                      {enrollment.status === 'completed'
                        ? '谢谢你完成研究'
                        : '你已退出研究'}
                    </h2>
                    <p>后续提醒已停止。</p>
                    {enrollment.status === 'completed' && (
                      <p>请按与研究者约定的时间参加访谈。</p>
                    )}
                  </section>
                )}
                {screen === 'background' && (
                  <Background
                    busy={busy}
                    save={(path, body) =>
                      mutate(path, {
                        ...body,
                        expected_revision: enrollment.revision,
                      })
                    }
                  />
                )}
                {screen === 'profile' && (
                  <ProfileForm
                    key={enrollment.revision}
                    schema={data.schema}
                    initial={enrollment.profile_draft}
                    busy={busy}
                    save={(profile, confirm) =>
                      mutate('profile/' + (confirm ? 'confirm' : 'draft'), {
                        profile,
                        expected_revision: enrollment.revision,
                      })
                    }
                  />
                )}
                {screen === 'dates' && (
                  <Dates
                    count={enrollment.protocol.total_days}
                    today={date || ''}
                    busy={busy}
                    submit={(body) =>
                      mutate('dates', {
                        ...body,
                        expected_revision: enrollment.revision,
                      })
                    }
                  />
                )}
                {screen === 'feishu' && (
                  <>
                    <Binding data={data} busy={busy} mutate={mutate} />
                    {!preparation && back}
                  </>
                )}
                {screen === 'instructions' && (
                  <Instructions
                    busy={busy}
                    next={() =>
                      mutate('instructions', {
                        expected_revision: enrollment.revision,
                      })
                    }
                  />
                )}
                {screen === 'final' && (
                  <FinalSurvey
                    busy={busy}
                    submit={(body) => mutate('final-survey', body)}
                  />
                )}
                {screen === 'start' && (
                  <section className="s2-card">
                    <h2>
                      {closed ? day?.date + ' 的回顾已提交' : '准备今天的安排'}
                    </h2>
                    {(formal || closed) && nextDate !== date ? (
                      <p>
                        {date && nextDate && date > nextDate
                          ? '已过约定日期，请联系研究者核对。'
                          : '下一次填写日期为 ' + nextDate + '，请当天再来。'}
                      </p>
                    ) : (
                      <>
                        <p>
                          {date} · {enrollment.timezone}
                          。请在约定的研究日开始，当天只需创建一次。
                        </p>
                        <button
                          disabled={busy}
                          className="primary"
                          onClick={() => mutate('days', {})}
                        >
                          开始今天
                        </button>
                      </>
                    )}
                    {day && active && (
                      <details>
                        <summary>查看当天记录</summary>
                        <Calendar
                          day={day}
                          plan={active.output}
                          busy={busy}
                          open={setNodeId}
                          go={go}
                          edit={() => {}}
                          act={act}
                        />
                      </details>
                    )}
                  </section>
                )}
                {day && !closed && (
                  <>
                    {nodeId && !node && (
                      <p className="s2-warning">
                        这段安排已更新，请查看最新计划。
                      </p>
                    )}
                    {screen === 'expired' && (
                      <section className="s2-card">
                        <h2>{day.date} 的安排已结束</h2>
                        <p>
                          已过当天的执行时间，不能继续更新任务。未完成的任务不会自动转到今天。
                        </p>
                        {day.setup ? (
                          <button
                            className="primary"
                            disabled={busy}
                            onClick={() => go('review')}
                          >
                            补交 {day.date} 的回顾
                          </button>
                        ) : (
                          <p>这一天没有保存任务，请联系研究者核对日期。</p>
                        )}
                      </section>
                    )}
                    {screen === 'morning' && (
                      <>
                        <p>开始安排任务前，请记录一下今天早上的感受。</p>
                        <StateForm
                          key={day.id}
                          day={day}
                          busy={busy}
                          submit={(body) => act('morning', body)}
                        />
                      </>
                    )}
                    {screen === 'setup' && (
                      <>
                        <SetupForm
                          key={day.id}
                          add={adding}
                          day={day}
                          busy={busy}
                          save={async (setup) => {
                            if (await act('setup', { setup })) {
                              setEditSetup(false)
                              setAdding(false)
                            }
                          }}
                        />
                        {editSetup && back}
                      </>
                    )}
                    {['calendar', 'generate', 'waiting'].includes(screen) && (
                      <>
                        {!data.model_configured && (
                          <p className="s2-warning">
                            暂时不能生成计划，请联系研究者。
                          </p>
                        )}
                        {latestJob &&
                          ['failed', 'stale'].includes(latestJob.status) && (
                            <p role="alert" className="s2-warning">
                              {latestJob.error ||
                                '安排发生变化，请核对后重试。'}
                              {latestJob.can_retry && (
                                <button
                                  disabled={busy || running}
                                  onClick={() =>
                                    act('retry', { job_id: latestJob.id })
                                  }
                                >
                                  重试
                                </button>
                              )}
                            </p>
                          )}
                      </>
                    )}
                    {screen === 'waiting' && (
                      <section className="s2-card" aria-busy="true">
                        <h2>正在处理你的安排…</h2>
                        <p>完成后页面会自动更新，请勿重复提交。</p>
                      </section>
                    )}
                    {screen === 'generate' && (
                      <section className="s2-card">
                        <h2>核对今天的任务</h2>
                        {day.setup?.tasks.map((t) => (
                          <p key={t.id}>
                            {t.title} · {t.target_minutes} 分钟
                          </p>
                        ))}
                        <div className="s2-actions">
                          <button
                            disabled={busy}
                            onClick={() => setEditSetup(true)}
                          >
                            修改任务与时间
                          </button>
                          <button
                            className="primary"
                            disabled={busy || !data.model_configured}
                            onClick={() => act('initial-plan')}
                          >
                            生成今日初稿
                          </button>
                        </div>
                      </section>
                    )}
                    {screen === 'question' && pendingState && (
                      <StateForm
                        key={pendingState.id}
                        day={day}
                        busy={busy}
                        submit={(body) =>
                          act('state-response', {
                            ...body,
                            node_id: pendingState.id,
                          })
                        }
                      />
                    )}
                    {screen === 'timing' && timing && (
                      <section className="s2-card">
                        <h2>刚才是询问状态的合适时机吗？</h2>
                        <div className="s2-actions">
                          {['不合适', '一般', '合适'].map((x, i) => (
                            <button
                              key={x}
                              disabled={busy}
                              onClick={() =>
                                act('timing-rating', {
                                  node_id: timing.id,
                                  rating: i + 1,
                                })
                              }
                            >
                              {x}
                            </button>
                          ))}
                          {formal && (
                            <button
                              disabled={busy}
                              onClick={() =>
                                act('timing-rating', {
                                  node_id: timing.id,
                                  skipped: true,
                                })
                              }
                            >
                              暂不评价
                            </button>
                          )}
                        </div>
                      </section>
                    )}
                    {screen === 'compare' && comparison && (
                      <>
                        <Options
                          key={comparison.id}
                          comparison={comparison}
                          day={day}
                          busy={busy}
                          submit={(body) => act('comparison', body)}
                        />
                        {stop}
                      </>
                    )}
                    {screen === 'candidate' && candidate && (
                      <section className="s2-card">
                        <h2>
                          {active ? '调整建议 · 待确认' : '今日初稿 · 待确认'}
                        </h2>
                        {formal && active && (
                          <FitScale
                            label="这条建议适合你现在的情况吗？（可选）"
                            max={5}
                            value={score}
                            change={(v) =>
                              setFit({ id: candidate.id, score: Number(v) })
                            }
                          />
                        )}
                        <PlanEditor
                          key={candidate.id}
                          day={
                            day.proposed_setup
                              ? { ...day, setup: day.proposed_setup }
                              : day
                          }
                          initial={candidate.output}
                          busy={busy}
                          confirm={(plan, reserved) =>
                            act('confirm-plan', {
                              plan_id: candidate.id,
                              plan,
                              fit: score,
                              confirm_reserved: reserved,
                            })
                          }
                        />
                        {active ? (
                          <button
                            disabled={busy}
                            onClick={() => {
                              if (unsaved.confirmLeave())
                                act('no-change', {
                                  plan_id: candidate.id,
                                  fit: score,
                                })
                            }}
                          >
                            不调整，继续原计划
                          </button>
                        ) : (
                          <button
                            disabled={busy}
                            onClick={() => {
                              if (unsaved.confirmLeave()) setEditSetup(true)
                            }}
                          >
                            返回修改任务与时间
                          </button>
                        )}
                      </section>
                    )}
                    {screen === 'calendar' && active && (
                      <>
                        {day.proposed_setup && (
                          <p className="s2-warning">
                            任务或时间修改尚未生效。请调整计划或请求建议并确认。
                          </p>
                        )}
                        <Calendar
                          day={day}
                          plan={active.output}
                          busy={busy}
                          go={go}
                          open={setNodeId}
                          act={act}
                          edit={(add) => {
                            setAdding(add)
                            setEditSetup(true)
                          }}
                        />
                      </>
                    )}
                    {screen === 'progress' && node && (
                      <>
                        <ProgressForm
                          key={node.id}
                          node={node}
                          day={day}
                          busy={busy}
                          submit={async (body) => {
                            if (await act('progress', body)) {
                              setNodeId('')
                              history.replaceState(null, '', location.pathname)
                            }
                          }}
                        />
                        {back}
                      </>
                    )}
                    {screen === 'state' && (
                      <>
                        <StateForm
                          day={day}
                          voluntary
                          busy={busy}
                          submit={async (body) => {
                            if (await act('voluntary-state', body))
                              setTab('workspace')
                          }}
                        />
                        {back}
                      </>
                    )}
                    {screen === 'review' && (
                      <>
                        <Review
                          day={day}
                          busy={busy}
                          submit={async (body) => {
                            if ((await act('review', body)) && !body.draft)
                              setTab('workspace')
                          }}
                        />
                        {back}
                      </>
                    )}
                  </>
                )}
                {enrollment.status === 'active' && screen !== 'researcher' && (
                  <div id="s2-more">
                    {['calendar', 'start'].includes(screen) && (
                      <div className="s2-actions">
                        <button disabled={busy} onClick={() => go('feishu')}>
                          飞书提醒
                        </button>
                      </div>
                    )}
                    <details className="s2-card">
                      <summary>退出研究</summary>
                      <p>
                        退出后解除飞书绑定，不再产生计划或发送提醒。现有研究记录保留供研究者按约定处理。
                      </p>
                      <button
                        disabled={busy}
                        onClick={() => {
                          if (window.confirm('确认退出研究并停止后续提醒？'))
                            mutate('withdraw', {})
                        }}
                      >
                        确认退出
                      </button>
                    </details>
                  </div>
                )}
              </>
            )}
          </>
        )}
      </main>
      {guide && (formal || enrollment) && (
        <Study2Guide close={() => setGuide(false)} />
      )}
    </div>
  )
}
function Researcher({
  initial,
  revision,
  busy,
  mutate,
}: {
  initial: Protocol
  revision: number
  busy: boolean
  mutate: (
    path: string,
    body: Record<string, unknown>,
  ) => Promise<Record<string, unknown> | null>
}) {
  const [error, setError] = useState('')
  const [exported, setExported] = useState<Record<string, unknown> | null>(null)
  const [attemptIndex, setAttemptIndex] = useState(0)
  const exportData = async () => {
    try {
      const r = await read<Record<string, unknown>>('researcher/export')
      setExported(r)
    } catch (e) {
      setError(String(e))
    }
  }
  const attempts = ((exported?.records as Record<string, unknown[]>)?.attempt ||
    []) as Record<string, unknown>[]
  return (
    <section className="s2-card">
      <h2>研究者设置与审计</h2>
      <Assignments busy={busy} mutate={mutate} />
      <details>
        <summary>历史预实验协议（只读，版本 {revision}）</summary>
        <p>仅供核对历史记录。新账号的参与安排以上方分配为准。</p>
        <textarea
          className="s2-config"
          aria-label="历史预实验协议"
          readOnly
          value={JSON.stringify(initial, null, 2)}
        />
      </details>
      <hr />
      <h3>历史预实验数据与实际提示词</h3>
      <button onClick={exportData}>读取研究记录</button>
      <p>
        <a href="/api/study2/researcher/export-archive">下载历史预实验数据包</a>
      </p>
      {error && <p role="alert">{error}</p>}
      {exported && (
        <>
          <button
            onClick={() => {
              const url = URL.createObjectURL(
                new Blob([JSON.stringify(exported, null, 2)], {
                  type: 'application/json',
                }),
              )
              const a = document.createElement('a')
              a.href = url
              a.download = 'humanos-study2-export.json'
              a.click()
              URL.revokeObjectURL(url)
            }}
          >
            下载完整 JSON（受限研究数据）
          </button>
          <p>
            共 {attempts.length}{' '}
            次模型请求，包括失败与修正。联系绑定标识和密钥不包含在导出中。
          </p>
          {attempts.length > 0 && (
            <>
              <label>
                选择模型请求
                <select
                  value={attemptIndex}
                  onChange={(e) => setAttemptIndex(Number(e.target.value))}
                >
                  {attempts.map((a, i) => (
                    <option key={String(a.id)} value={i}>
                      {String(a.created_at)} · {String(a.condition)} ·{' '}
                      {String(a.status)}
                    </option>
                  ))}
                </select>
              </label>
              <pre>{JSON.stringify(attempts[attemptIndex], null, 2)}</pre>
            </>
          )}
        </>
      )}
    </section>
  )
}
