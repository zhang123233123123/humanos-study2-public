'use client'
import { StudyForm } from './form'
import { useState } from 'react'
import { Answer, Profile, Schema } from './types'

export function ProfileForm({
  schema,
  initial,
  save,
  busy,
}: {
  schema: Schema
  initial: Profile
  save: (p: Profile, confirm: boolean) => void
  busy: boolean
}) {
  const [answers, setAnswers] = useState(initial.answers)
  const [confirmed, setConfirmed] = useState(false)
  const update = (id: string, answer: Answer) => {
    setAnswers((a) => ({ ...a, [id]: answer }))
    setConfirmed(false)
  }
  const rest = answers['4a']
  const showRest =
    rest?.status === 'task_dependent' ||
    (rest?.status === 'explicit' &&
      (rest.value === 'scheduled' || rest.value === 'optional'))
  return (
    <section className="s2-card">
      <h2>你的工作方式</h2>
      <p>
        请填写你通常的工作习惯与偏好，不代表你此刻的状态。修改后请再次确认。
      </p>
      <StudyForm
        busy={busy}
        onSubmit={(e) => {
          e.preventDefault()
          save({ answers, confirmed }, true)
        }}
      >
        {schema.map((group) => (
          <fieldset key={group.dimension}>
            <legend>{group.name}</legend>
            {group.questions.map((q) => {
              if (q.id === '4b' && !showRest) return null
              const a = answers[q.id]
              return (
                <div className="s2-question" key={q.id}>
                  <h3>{q.text}</h3>
                  <div className="s2-choices">
                    {q.options.map((o) => (
                      <label key={o.value}>
                        <input
                          type={q.multi ? 'checkbox' : 'radio'}
                          name={q.id}
                          checked={
                            a?.status === 'explicit' &&
                            (q.multi
                              ? Array.isArray(a.value) &&
                                a.value.includes(o.value)
                              : a.value === o.value)
                          }
                          onChange={() => {
                            if (q.multi) {
                              const values =
                                a?.status === 'explicit' &&
                                Array.isArray(a.value)
                                  ? a.value
                                  : []
                              update(q.id, {
                                status: 'explicit',
                                value: values.includes(o.value)
                                  ? values.filter((v) => v !== o.value)
                                  : [...values, o.value],
                              })
                            } else
                              update(q.id, {
                                status: 'explicit',
                                value: o.value,
                              })
                          }}
                        />
                        {o.label}
                      </label>
                    ))}
                  </div>
                  {((q.id === '3a' && a?.value === 'other') ||
                    (q.id === '4b' && a?.value === '20plus')) &&
                    a.status === 'explicit' && (
                      <label>
                        具体分钟 {q.id === '4b' && '（可不填，按 20 分钟）'}
                        <input
                          type="number"
                          min={q.id === '3a' ? 10 : 20}
                          max={q.id === '3a' ? 180 : 120}
                          step="1"
                          required={q.id === '3a'}
                          value={a.custom_minutes ?? ''}
                          onChange={(e) =>
                            update(q.id, {
                              ...a,
                              custom_minutes:
                                e.target.value === ''
                                  ? undefined
                                  : Number(e.target.value),
                            })
                          }
                        />
                      </label>
                    )}
                  <div className="s2-choices">
                    {q.id !== '3a' && (
                      <label>
                        <input
                          type="radio"
                          name={q.id}
                          checked={a?.status === 'task_dependent'}
                          onChange={() =>
                            update(q.id, { status: 'task_dependent', note: '' })
                          }
                        />
                        看任务而定（请说明）
                      </label>
                    )}
                    <label>
                      <input
                        type="radio"
                        name={q.id}
                        checked={a?.status === 'no_preference'}
                        onChange={() =>
                          update(q.id, { status: 'no_preference' })
                        }
                      />
                      {q.id === '3a'
                        ? '看任务而定或没有固定偏好'
                        : '没有固定偏好或说不清'}
                    </label>
                  </div>
                  {a?.status === 'task_dependent' && (
                    <textarea
                      aria-label={q.text + '说明'}
                      required
                      maxLength={2000}
                      value={a.note || ''}
                      onChange={(e) =>
                        update(q.id, { ...a, note: e.target.value })
                      }
                    />
                  )}
                </div>
              )
            })}
          </fieldset>
        ))}
        <label className="s2-check">
          <input
            type="checkbox"
            checked={confirmed}
            onChange={(e) => setConfirmed(e.target.checked)}
            required
          />
          我已确认以上回答
        </label>
        <div className="s2-actions">
          <button
            type="button"
            disabled={busy}
            onClick={() => save({ answers, confirmed: false }, false)}
          >
            保存草稿
          </button>
          <button className="primary" disabled={busy || !confirmed}>
            确认工作方式
          </button>
        </div>
      </StudyForm>
    </section>
  )
}
