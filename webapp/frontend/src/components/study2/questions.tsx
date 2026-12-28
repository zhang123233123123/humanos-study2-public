'use client'
import { Timeline } from './calendar'
import { StudyForm } from './form'
import { useId, useState } from 'react'
import { Comparison, Day, Mutate, Node } from './types'
import { clock, iso, local } from './plan'

export function Scale({
  label,
  max,
  value,
  change,
  endpoints,
  optional = false,
}: {
  label: string
  max: number
  value?: number | string
  change: (n: number | string) => void
  endpoints?: string
  optional?: boolean
}) {
  const name = useId()
  const options: (number | string)[] = Array.from(
    { length: max },
    (_, i) => i + 1,
  )
  if (optional) options.push('na')
  return (
    <fieldset className="s2-scale">
      <legend>{label}</legend>
      {endpoints && <small>{endpoints}</small>}
      <div className="s2-rating">
        {options.map((n) => (
          <label key={n}>
            <input
              type="radio"
              name={name}
              required
              value={n}
              checked={value === n}
              onChange={() => change(n)}
            />
            <span>{n === 'na' ? '不适用' : n}</span>
          </label>
        ))}
      </div>
    </fieldset>
  )
}
export function StateForm({
  day,
  submit,
  busy,
  voluntary = false,
}: {
  day: Day
  submit: (p: Record<string, unknown>) => void
  busy: boolean
  voluntary?: boolean
}) {
  const [values, setValues] = useState<Record<string, number | string>>({})
  return (
    <StudyForm
      busy={busy}
      className="s2-card"
      onSubmit={(e) => {
        e.preventDefault()
        submit(values)
      }}
    >
      <h2>{voluntary ? '主动更新此刻状态' : '你现在感觉怎么样？'}</h2>
      <p>
        {day.morning_done !== undefined
          ? '请与平时比较，3 表示和平时一样。'
          : '回答的是此刻的感受，即使刚才的任务已经结束了一段时间。'}
      </p>
      {(['energy', 'focus', 'stress'] as const).map((k, i) => (
        <Scale
          key={k}
          label={
            ['精力', '专注', day.morning_done === undefined ? '压力' : '紧张'][
              i
            ]
          }
          max={day.protocol.state_scale}
          value={values[k]}
          endpoints={`1 ${day.protocol.state_labels[k][0]} — ${day.protocol.state_scale} ${day.protocol.state_labels[k][1]}`}
          change={(n) => setValues((v) => ({ ...v, [k]: n }))}
        />
      ))}
      <div className="s2-actions">
        <button className="primary" disabled={busy}>
          保存当前状态
        </button>
        {!voluntary && (
          <button
            type="button"
            disabled={busy}
            onClick={() => submit({ skipped: true })}
          >
            这次跳过
          </button>
        )}
      </div>
    </StudyForm>
  )
}
export function ProgressForm({
  node,
  day,
  submit,
  busy,
}: {
  node: Node
  day: Day
  submit: (p: Record<string, unknown>) => void
  busy: boolean
}) {
  const [status, setStatus] = useState('')
  const [remaining, setRemaining] = useState('')
  const [extra, setExtra] = useState('')
  const [stopped, setStopped] = useState('')
  const [reason, setReason] = useState('')
  const [today, setToday] = useState('')
  const [unavailable, setUnavailable] = useState(false)
  const [from, setFrom] = useState('')
  const [to, setTo] = useState('')
  const task = day.setup?.tasks.find((t) => t.id === node.task_id)
  return (
    <StudyForm
      busy={busy}
      className="s2-card"
      onSubmit={(e) => {
        e.preventDefault()
        submit({
          node_id: node.id,
          status,
          ...(status === 'still_working'
            ? { extra_minutes: Number(extra) }
            : {
                remaining_minutes: Number(remaining),
                stopped_at: stopped || undefined,
                ...(day.can_report_state !== false &&
                ['paused', 'stop_today'].includes(status)
                  ? { reason }
                  : {}),
                ...(status === 'paused' && today !== ''
                  ? { today_remaining_minutes: Number(today) }
                  : {}),
                ...(status === 'paused' && unavailable
                  ? {
                      new_unavailability: [
                        {
                          start_at: iso(from, day.timezone),
                          end_at: iso(to, day.timezone),
                          title: '用户报告的新增不可用时间',
                        },
                      ],
                    }
                  : {}),
              }),
        })
      }}
    >
      <h2>刚才这项任务现在怎么样了？</h2>
      <p>
        <strong>{task?.title}</strong> · 本段{' '}
        {clock(node.start_at, day.timezone)}–{clock(node.end_at, day.timezone)}
      </p>
      <label>
        进度
        <select
          required
          value={status}
          onChange={(e) => setStatus(e.target.value)}
        >
          <option value="">请选择</option>
          <option value="completed">已完成这段任务</option>
          <option value="still_working">还在做</option>
          <option value="paused">
            {day.morning_done === undefined
              ? '暂停 / 尚未开始 / 今天不做了'
              : '暂停 / 尚未开始'}
          </option>
          {day.morning_done !== undefined && (
            <option value="stop_today">今天不再做这项</option>
          )}
        </select>
      </label>
      {status === 'still_working' ? (
        <label>
          还需要多少分钟？
          <input
            type="number"
            min="1"
            max="240"
            required
            value={extra}
            onChange={(e) => setExtra(e.target.value)}
          />
          <small>顺延会检查固定事项和截止；这次不会询问状态。</small>
        </label>
      ) : (
        status && (
          <>
            <label>
              这整项任务还剩多少分钟？
              <input
                type="number"
                min="0"
                max="1440"
                required
                value={remaining}
                onChange={(e) => setRemaining(e.target.value)}
              />
              <small>
                当前记录：整项剩余 {task?.remaining_minutes} 分钟；今天目标剩余{' '}
                {task?.target_minutes} 分钟。整项全部完成才填 0。
              </small>
            </label>
            <label>
              实际停止 / 完成时间（可选；迟报完成时必填）
              <input
                type="datetime-local"
                min={day.date + 'T00:00'}
                max={day.date + 'T23:59'}
                value={local(stopped, day.timezone)}
                onChange={(e) =>
                  setStopped(
                    e.target.value ? iso(e.target.value, day.timezone) : '',
                  )
                }
              />
            </label>
            {day.can_report_state !== false &&
              ['paused', 'stop_today'].includes(status) && (
                <label>
                  停下的原因（可选）
                  <textarea
                    value={reason}
                    maxLength={2000}
                    placeholder="想休息、临时有事、任务卡住、想做另一项……"
                    onChange={(e) => setReason(e.target.value)}
                  />
                </label>
              )}
            {status === 'paused' && (
              <>
                <label>
                  调整今天后续目标（可选，分钟）
                  <input
                    type="number"
                    min="0"
                    max="1440"
                    value={today}
                    onChange={(e) => setToday(e.target.value)}
                  />
                  <small>
                    今天不再做这项任务可填 0；不填则根据本次进度扣减今天目标。
                  </small>
                </label>
                <label className="s2-check">
                  <input
                    type="checkbox"
                    checked={unavailable}
                    onChange={(e) => setUnavailable(e.target.checked)}
                  />
                  新增了一段不可用时间（如临时会议）
                </label>
                {unavailable && (
                  <div className="s2-grid">
                    <label>
                      开始
                      <input
                        required
                        type="datetime-local"
                        min={day.date + 'T00:00'}
                        max={day.date + 'T23:59'}
                        value={from}
                        onChange={(e) => setFrom(e.target.value)}
                      />
                    </label>
                    <label>
                      结束
                      <input
                        required
                        type="datetime-local"
                        min={day.date + 'T00:00'}
                        max={day.date + 'T23:59'}
                        value={to}
                        onChange={(e) => setTo(e.target.value)}
                      />
                    </label>
                  </div>
                )}
              </>
            )}
          </>
        )
      )}
      <button className="primary" disabled={busy || !status}>
        更新进度
      </button>
    </StudyForm>
  )
}
export function CompareForm({
  comparison,
  day,
  submit,
  busy,
}: {
  comparison: Comparison
  day: Day
  submit: (p: Record<string, unknown>) => void
  busy: boolean
}) {
  const [ratings, setRatings] = useState(comparison.ratings || {})
  const [choice, setChoice] = useState('')
  const [reason, setReason] = useState('')
  return (
    <section className="s2-card">
      <h2>比较两份建议</h2>
      <p>
        两份都只是建议。先分别评价，再选择；选择后仍可以编辑，确认后才用于执行。
      </p>
      <StudyForm
        busy={busy}
        onSubmit={(e) => {
          e.preventDefault()
          submit({ comparison_id: comparison.id, ratings, choice, reason })
        }}
      >
        <div className="s2-compare">
          {['X', 'Y'].map((label) => (
            <div key={label}>
              <h3>方案 {label}</h3>
              <Timeline
                peer={comparison.options[label === 'X' ? 'Y' : 'X']}
                plan={comparison.options[label]}
                day={day}
              />
              {[
                [
                  'appropriate',
                  '考虑剩余任务、截止时间和当前情况，这份调整后的计划有多合适？',
                  '1 非常不合适 — 5 非常合适',
                ],
                [
                  'state_fit',
                  '这份调整后的计划有多符合你现在的精力、专注和压力状况？',
                  '1 完全不符合 — 5 非常符合',
                ],
                [
                  'feasible',
                  '在你目前的情况下，按这份调整后的计划去做有多可行？',
                  '1 完全不可行 — 5 非常可行',
                ],
              ].map(([key, question, endpoints]) => (
                <Scale
                  key={key}
                  label={question}
                  max={5}
                  endpoints={endpoints}
                  value={ratings[label]?.[key]}
                  change={(v) =>
                    setRatings((r) => ({
                      ...r,
                      [label]: { ...r[label], [key]: Number(v) },
                    }))
                  }
                />
              ))}
            </div>
          ))}
        </div>
        <label>
          你选择
          <select
            value={choice}
            required
            onChange={(e) => setChoice(e.target.value)}
          >
            <option value="">请选择</option>
            <option value="X">方案 X</option>
            <option value="Y">方案 Y</option>
            <option value="no_change">不调整，继续原计划</option>
          </select>
        </label>
        <label>
          请简要说明原因（至少 10 个非空白字符）
          <textarea
            required
            value={reason}
            onChange={(e) => setReason(e.target.value)}
          />
        </label>
        <div className="s2-actions">
          <button
            type="button"
            disabled={busy}
            onClick={() =>
              submit({ comparison_id: comparison.id, ratings, draft: true })
            }
          >
            保存评分草稿
          </button>
          <button className="primary" disabled={busy}>
            提交评价和选择
          </button>
        </div>
      </StudyForm>
    </section>
  )
}
export function DailyReview({
  day,
  submit,
  busy,
}: {
  day: Day
  submit: (p: Record<string, unknown>) => void
  busy: boolean
}) {
  const [answers, setAnswers] = useState<Record<string, unknown>>(
    day.review_draft || {},
  )
  const [close, setClose] = useState(false)
  const marks = (answers.task_marks || {}) as Record<string, string>
  return (
    <section className="s2-card">
      <h2>{day.date} 的回顾</h2>
      <StudyForm
        busy={busy}
        onSubmit={(e) => {
          e.preventDefault()
          submit({ answers })
        }}
      >
        {[
          'HumanOS 对我今天管理任务有帮助。',
          '今天的计划对我来说是能够实际执行的。',
          '今天的计划适合我实际的精力和专注状况。',
        ].map((q, i) => (
          <Scale
            key={q}
            label={q}
            max={5}
            optional
            value={answers['e' + (i + 1)] as string | number}
            endpoints="1 非常不同意 — 5 非常同意；也可选不适用"
            change={(v) => setAnswers((a) => ({ ...a, ['e' + (i + 1)]: v }))}
          />
        ))}
        <Scale
          label="你觉得今天询问状态的次数怎么样？"
          max={5}
          value={answers.frequency as number}
          endpoints="1 太少 · 3 刚好 · 5 太多（不包括进度提醒和研究评价题）"
          change={(v) => setAnswers((a) => ({ ...a, frequency: v }))}
        />
        <label>
          {day.review_question}
          <textarea
            required
            value={String(answers.moment || '')}
            placeholder="可以填“没有”"
            onChange={(e) =>
              setAnswers((a) => ({ ...a, moment: e.target.value }))
            }
          />
        </label>
        <fieldset>
          <legend>任务补标（不改写白天记录）</legend>
          {day.setup?.tasks.map((t) => (
            <label key={t.id}>
              {t.title}
              <select
                value={marks[t.id] || 'unmarked'}
                onChange={(e) =>
                  setAnswers((a) => ({
                    ...a,
                    task_marks: { ...marks, [t.id]: e.target.value },
                  }))
                }
              >
                <option value="unmarked">尚未补标</option>
                <option value="completed">已完成</option>
                <option value="not_completed">未完成</option>
              </select>
            </label>
          ))}
        </fieldset>
        <label className="s2-check">
          <input
            type="checkbox"
            checked={close}
            onChange={(e) => setClose(e.target.checked)}
            required
          />
          提交后结束今天并停止后续提醒
        </label>
        <div className="s2-actions">
          <button
            type="button"
            disabled={busy}
            onClick={() => submit({ answers, draft: true })}
          >
            保存回顾草稿
          </button>
          <button className="primary" disabled={busy || !close}>
            提交并结束今天
          </button>
        </div>
      </StudyForm>
    </section>
  )
}
export function FinalSurvey({
  submit,
  busy,
}: {
  submit: (p: Record<string, unknown>) => void
  busy: boolean
}) {
  const [v, setV] = useState<Record<string, number | string>>({})
  return (
    <section className="s2-card">
      <h2>研究结束评价</h2>
      <StudyForm
        busy={busy}
        onSubmit={(e) => {
          e.preventDefault()
          submit(v)
        }}
      >
        {['这个系统的功能满足我的需求。', '这个系统容易使用。'].map((q, i) => (
          <Scale
            key={q}
            label={q}
            max={7}
            endpoints="1 非常不同意 — 7 非常同意"
            value={v['u' + (i + 1)]}
            change={(n) => setV((x) => ({ ...x, ['u' + (i + 1)]: n }))}
          />
        ))}
        <button className="primary" disabled={busy}>
          提交结束评价
        </button>
      </StudyForm>
    </section>
  )
}
