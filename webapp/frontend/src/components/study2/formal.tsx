'use client'
import { useState, useEffect } from 'react'
import { PlanTimeline } from '../part-a/plan-timeline'
import { Day, Comparison, Mutate, Interval } from './types'
import { StudyForm } from './form'
import { Scale } from './questions'
import { local } from './plan'

type Submit = {
  busy: boolean
  submit: (values: Record<string, unknown>) => void
}
export function Dates({
  count,
  today,
  busy,
  submit,
}: Submit & { count: number; today: string }) {
  const [dates, setDates] = useState(() => Array<string>(count).fill(''))
  const [outlines, setOutlines] = useState(() => Array<string>(count).fill(''))
  const sorted = dates.every((v, i) => v >= today && (!i || v > dates[i - 1]))
  return (
    <StudyForm
      busy={busy}
      className="s2-card"
      onSubmit={(e) => {
        e.preventDefault()
        if (sorted) submit({ dates, outlines })
      }}
    >
      <h2>确认学习日</h2>
      <p>
        请按与研究者约定的日期填写。
        {count > 1
          ? '可以不连续，请选择安排相近的日子，避开考试周或只有半天可用的日子。'
          : ''}
        每天至少有 3 项真实学习任务，合计至少 3 小时，上午和下午都能学习。
      </p>
      {dates.map((v, i) => (
        <div key={i} className="s2-grid">
          <label>
            第 {i + 1} 天
            <input
              required
              type="date"
              min={today}
              value={v}
              onChange={(e) =>
                setDates(dates.map((x, j) => (i === j ? e.target.value : x)))
              }
            />
          </label>
          <label>
            大致任务（可选）
            <input
              maxLength={300}
              placeholder="例如阅读、写作、复习"
              value={outlines[i]}
              onChange={(e) =>
                setOutlines(
                  outlines.map((x, j) => (i === j ? e.target.value : x)),
                )
              }
            />
          </label>
        </div>
      ))}
      {!sorted && dates.every(Boolean) && (
        <p role="alert">请按先后顺序填写不同日期。</p>
      )}
      <p>实际任务在当天早上填写。日期确认后无法自行修改，请核对后提交。</p>
      <button className="primary" disabled={!sorted}>
        确认日期并继续
      </button>
    </StudyForm>
  )
}

export function BlindChoices({
  comparison: c,
  day,
  busy,
  submit,
}: Submit & { comparison: Comparison; day: Day }) {
  const initial = c.phase === 'initial'
  const labels = Object.keys(c.options)
  const [tab, setTab] = useState(labels[0])
  const [ratings, setRatings] = useState(c.ratings)
  const [choice, choose] = useState('')
  const [reason, setReason] = useState('')
  const [start, setStart] = useState('')
  const setup = (day.proposed_setup || day.setup)!
  const output = c.options[tab]
  const inZone = (b: Interval) => ({
    ...b,
    start_at: local(b.start_at, day.timezone),
    end_at: local(b.end_at, day.timezone),
  })
  const complete = (l: string) => !!(ratings[l]?.fit && ratings[l]?.feasibility)
  const ready = labels.every(complete)
  const data = { comparison_id: c.id, ratings }
  return (
    <StudyForm
      busy={busy}
      className="s2-card"
      onSubmit={(e) => {
        e.preventDefault()
        if (!initial || ready)
          submit({ ...data, choice, reason, start_from: start })
      }}
    >
      <h2>{initial ? '查看今天的备选安排' : '接下来想怎么安排？'}</h2>
      <p>
        {initial
          ? '请逐份查看并评价。全部评完后，选择最愿意执行的一份。'
          : '只展示有变化的安排。选择后还可以编辑，确认后才会替换当前安排。'}
      </p>
      <div className="s2-actions">
        {labels.map((l) => (
          <button
            key={l}
            type="button"
            aria-pressed={tab === l}
            className={tab === l ? 'primary' : ''}
            onClick={() => setTab(l)}
          >
            安排 {l}
            {initial && complete(l) ? ' ✓' : ''}
          </button>
        ))}
      </div>
      <div className="s2-options">
        <div className="s2-preview" aria-label={'安排 ' + tab}>
          <PlanTimeline
            availability={setup.availability.map(inZone)}
            fixedEvents={setup.fixed_events.map(inZone)}
            blocks={output.blocks.map((b) => ({
              ...inZone(b),
              title: setup.tasks.find((t) => t.id === b.task_id)?.title,
            }))}
            breaks={output.breaks.map(inZone)}
            taskOrder={setup.tasks.map((t) => t.title)}
            pxPerMinute={1.1}
          />
        </div>
        <div>
          <h3>安排 {tab}</h3>
          {initial && (
            <>
              {(['fit', 'feasibility'] as const).map((k, i) => (
                <Scale
                  key={k}
                  label={
                    i
                      ? '在给定的任务和时间条件下，我觉得自己能够照着这份计划执行。'
                      : '总体而言，这份计划符合我希望采用的工作安排方式。'
                  }
                  max={5}
                  endpoints={
                    i
                      ? '1 完全无法照着执行 — 5 完全可以照着执行'
                      : '1 完全不符合 — 5 完全符合'
                  }
                  value={ratings[tab]?.[k]}
                  change={(n) =>
                    setRatings({
                      ...ratings,
                      [tab]: { ...ratings[tab], [k]: Number(n) },
                    })
                  }
                />
              ))}
              <div className="s2-actions">
                <button
                  type="button"
                  onClick={() => submit({ ...data, draft: true })}
                >
                  保存评分
                </button>
                {!ready && (
                  <button
                    type="button"
                    disabled={!complete(tab)}
                    onClick={() => setTab(labels.find((l) => !complete(l))!)}
                  >
                    查看下一份
                  </button>
                )}
              </div>
              <p role="status">
                已评 {labels.filter(complete).length} / {labels.length} 份
              </p>
            </>
          )}
          {(!initial || ready) && (
            <>
              <label>
                {initial ? '最愿意执行的安排' : '我的选择'}
                <select
                  value={choice}
                  required
                  onChange={(e) => choose(e.target.value)}
                >
                  <option value="">请选择</option>
                  {labels.map((l) => (
                    <option key={l} value={l}>
                      安排 {l}
                    </option>
                  ))}
                  {initial ? (
                    <option value="none">没有明显偏好</option>
                  ) : (
                    <>
                      <option value="keep">维持原安排</option>
                      <option value="skip">跳过本次选择</option>
                    </>
                  )}
                </select>
              </label>
              {choice === 'none' && (
                <label>
                  选择一份作为修改起点，仍保留“没有明显偏好”的回答
                  <select
                    value={start}
                    required
                    onChange={(e) => setStart(e.target.value)}
                  >
                    <option value="">请选择</option>
                    {labels.map((l) => (
                      <option key={l}>{l}</option>
                    ))}
                  </select>
                </label>
              )}
              {initial && (
                <label>
                  请简要说明选择原因
                  <textarea
                    required
                    maxLength={1000}
                    value={reason}
                    onChange={(e) => setReason(e.target.value)}
                  />
                </label>
              )}
              <button className="primary" disabled={!choice}>
                {['skip', 'keep'].includes(choice)
                  ? '提交选择'
                  : '保存选择，进入核对'}
              </button>
            </>
          )}
        </div>
      </div>
    </StudyForm>
  )
}

export function Evening({ day, busy, submit }: Submit & { day: Day }) {
  const [answers, update] = useState<Record<string, unknown>>(
    day.review_draft || {},
  )
  const marks = (answers.task_marks || {}) as Record<string, string>
  const field = (k: string, v: unknown) => update({ ...answers, [k]: v })
  const items = {
    fit: '今天各个时段的任务安排与我当时的实际状态相匹配。',
    feasibility: '考虑到今天的实际情况，这份计划对我来说是可以执行的。',
    help: '今天情况发生变化时，系统帮助我合理地调整了接下来的安排。',
    burden: '今天使用系统所需的操作和反馈给我带来了负担。',
    u1: '这个系统的功能能够满足我的需求。',
    u2: '这个系统很容易使用。',
  }
  const note = day.rate_plans ? 'reflection' : 'missed'
  return (
    <StudyForm
      busy={busy}
      className="s2-card"
      onSubmit={(e) => {
        e.preventDefault()
        submit({ answers })
      }}
    >
      <h2>{day.date} 的回顾</h2>
      <p>
        请回顾今天实际使用的计划，包括你自己做过的调整。逐项核对今天的目标。提交后将结束今天的安排并停止提醒。
      </p>
      {day.setup?.tasks.map((t) => (
        <label key={t.id}>
          {t.title}
          <select
            required
            value={marks[t.id] || ''}
            onChange={(e) =>
              field('task_marks', { ...marks, [t.id]: e.target.value })
            }
          >
            <option value="">请选择</option>
            <option value="completed">已完成</option>
            <option value="not_completed">未完成</option>
            <option value="deferred">已延期</option>
            <option value="cancelled">已取消</option>
            <option value="unmarked">无法判断</option>
          </select>
        </label>
      ))}
      {!day.rate_plans &&
        Object.entries(items).map(([k, label]) =>
          k === 'help' ? (
            <label key={k}>
              {label}
              <select
                required
                value={String(answers[k] ?? '')}
                onChange={(e) =>
                  field(k, Number(e.target.value) || e.target.value)
                }
              >
                <option value="">请选择</option>
                {['完全不同意', '不同意', '一般', '同意', '完全同意'].map(
                  (v, i) => (
                    <option key={i} value={i + 1}>
                      {i + 1} · {v}
                    </option>
                  ),
                )}
                <option value="no_adjustment">没有需要调整</option>
                <option value="unknown">无法判断</option>
              </select>
            </label>
          ) : (
            <Scale
              key={k}
              label={label}
              max={k.startsWith('u') ? 7 : 5}
              endpoints="从完全不同意到完全同意"
              value={answers[k] as number}
              change={(n) => field(k, n)}
            />
          ),
        )}
      {day.rate_plans ? (
        <label>
          今天选择安排时，你主要考虑什么？（可选）
          <textarea
            maxLength={1000}
            value={String(answers[note] ?? '')}
            onChange={(e) => field(note, e.target.value)}
          />
        </label>
      ) : (
        day.can_report_state && (
          <>
            <label>
              今天有没有希望系统先了解你的状态再调整，但它没有问的时刻？（可选）
              <select
                value={String(answers.missed ?? '')}
                onChange={(e) =>
                  update({
                    ...answers,
                    missed: e.target.value,
                    missed_event: '',
                  })
                }
              >
                <option value="">不回答</option>
                <option value="yes">有</option>
                <option value="no">没有</option>
                <option value="unsure">不确定</option>
              </select>
            </label>
            {answers.missed === 'yes' && (
              <label>
                对应的任务段（可选）
                <select
                  value={String(answers.missed_event ?? '')}
                  onChange={(e) => field('missed_event', e.target.value)}
                >
                  <option value="">暂不标记</option>
                  {day.nodes
                    .filter((n) => n.status !== 'superseded')
                    .map((n) => (
                      <option value={n.id} key={n.id}>
                        {local(n.start_at, day.timezone).slice(-5)} ·{' '}
                        {
                          day.setup?.tasks.find((t) => t.id === n.task_id)
                            ?.title
                        }
                      </option>
                    ))}
                </select>
              </label>
            )}
          </>
        )
      )}
      <div className="s2-actions">
        <button type="button" onClick={() => submit({ draft: true, answers })}>
          保存草稿
        </button>
        <button className="primary">提交并结束今天</button>
      </div>
    </StudyForm>
  )
}

export function Assignments({
  busy,
  mutate,
}: {
  busy: boolean
  mutate: Mutate
}) {
  const [user, setUser] = useState('')
  const [track, setTrack] = useState('')
  const [assigned, setAssigned] = useState<
    { participant_code: string; track: string; owner: string }[] | null
  >(null)
  const [failed, setFailed] = useState(false)
  const [rev, reload] = useState(0)
  useEffect(() => {
    let live = true
    setFailed(false)
    fetch('/api/study2/researcher/allocations', { cache: 'no-store' })
      .then(async (r) => {
        if (!r.ok) throw Error()
        const v = await r.json()
        if (live) setAssigned(v.data)
      })
      .catch(() => {
        if (live) setFailed(true)
      })
    return () => {
      live = false
    }
  }, [rev])
  const tracks = { main: '四天主实验', supplement: '一天补充实验' }
  return (
    <section className="s2-card">
      <h3>正式研究 · 账号分配</h3>
      <p>每个账号只参加一项。确认日期后系统分配顺序，已入组的账号不能改组。</p>
      {failed ? (
        <button type="button" onClick={() => reload(rev + 1)}>
          无法读取分配记录，点击重试
        </button>
      ) : assigned === null ? (
        <p>正在读取分配记录…</p>
      ) : (
        <>
          {assigned.length === 0 && <p>尚无分配记录。</p>}
          {Object.entries(tracks).map(([k, name]) => (
            <details key={k}>
              <summary>
                {name} · {assigned.filter((x) => x.track === k).length} 人
              </summary>
              {assigned
                .filter((x) => x.track === k)
                .map((x) => (
                  <p key={x.owner}>
                    {x.participant_code} · {x.owner}
                  </p>
                ))}
              <a href={'/api/study2/researcher/export-archive/' + k}>
                导出{name}数据包
              </a>
            </details>
          ))}
          <StudyForm
            busy={busy}
            onSubmit={async (e) => {
              e.preventDefault()
              if (
                await mutate('researcher/assign', {
                  user_id: user.trim(),
                  track,
                })
              ) {
                setUser('')
                setTrack('')
                reload(rev + 1)
              }
            }}
          >
            <label>
              已有实验账号的用户 ID 或邮箱
              <input
                required
                value={user}
                onChange={(e) => setUser(e.target.value)}
              />
            </label>
            <label>
              实验类型
              <select
                required
                value={track}
                onChange={(e) => setTrack(e.target.value)}
              >
                <option value="">请选择</option>
                {Object.entries(tracks).map(([k, n]) => (
                  <option value={k} key={k}>
                    {n}
                  </option>
                ))}
              </select>
            </label>
            <button className="primary">确认分配</button>
          </StudyForm>
        </>
      )}
    </section>
  )
}
