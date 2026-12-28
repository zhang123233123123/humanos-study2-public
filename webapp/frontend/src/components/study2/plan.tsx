'use client'
import { Timeline } from './calendar'
import { StudyForm } from './form'
import { useState } from 'react'
import { DateTime } from 'luxon'
import { Day, Interval, PlanOutput, Setup, Task } from './types'

export function local(value: string, zone: string) {
  return value
    ? DateTime.fromISO(value).setZone(zone).toFormat("yyyy-MM-dd'T'HH:mm")
    : ''
}
export function iso(value: string, zone: string) {
  return (
    DateTime.fromISO(value, { zone }).toISO({
      suppressSeconds: false,
      suppressMilliseconds: true,
    }) || value
  )
}
export function clock(value: string, zone: string) {
  return DateTime.fromISO(value).setZone(zone).toFormat('HH:mm')
}
export function TimeInput({
  optional = false,
  value,
  zone,
  date,
  change,
  label,
}: {
  value: string
  zone: string
  date: string
  change: (s: string) => void
  label: string
  optional?: boolean
}) {
  return (
    <label>
      {label}
      <input
        type="datetime-local"
        min={date + 'T00:00'}
        max={date + 'T23:59'}
        required={!optional}
        value={local(value, zone)}
        onChange={(e) =>
          change(e.target.value ? iso(e.target.value, zone) : '')
        }
      />
    </label>
  )
}
export function SetupForm({
  day,
  busy,
  save,
  add = false,
}: {
  day: Day
  busy: boolean
  add?: boolean
  save: (s: Setup) => void
}) {
  const at = (time: string) => iso(day.date + 'T' + time, day.timezone)
  const task = (): Task => ({
    id: crypto.randomUUID(),
    title: '',
    remaining_minutes: 60,
    target_minutes: 60,
    deadline_at: day.morning_done !== undefined ? '' : at('21:30'),
    priority: 0,
    effort: 0,
    depends_on: [],
  })
  const [times, setTimes] = useState(false)
  const [value, setValue] = useState<Setup>(() => {
    const existing = day.proposed_setup || day.setup
    if (existing)
      return add
        ? { ...existing, tasks: [...existing.tasks, task()] }
        : existing
    return {
      tasks:
        day.morning_done !== undefined ? [task(), task(), task()] : [task()],
      availability: day.evening_test
        ? [{ start_at: at('19:30'), end_at: at('23:30') }]
        : [
            { start_at: at('09:00'), end_at: at('12:00') },
            { start_at: at('14:00'), end_at: at('18:00') },
          ],
      fixed_events: [],
    }
  })
  const patch = (index: number, body: Partial<Task>) =>
    setValue((v) => ({
      ...v,
      tasks: v.tasks.map((t, i) => (i === index ? { ...t, ...body } : t)),
    }))
  const intervals = (
    kind: 'availability' | 'fixed_events' | 'preferred_free',
    title: string,
  ) => (
    <fieldset>
      <legend>{title}</legend>
      {(value[kind] || []).map((x, i) => {
        const change = (key: keyof Interval, val: string) =>
          setValue((v) => ({
            ...v,
            [kind]: (v[kind] || []).map((r, j) =>
              j === i ? { ...r, [key]: val } : r,
            ),
          }))
        return (
          <div className="s2-grid" key={i}>
            <TimeInput
              label="开始"
              value={x.start_at}
              date={day.date}
              zone={day.timezone}
              change={(s) => change('start_at', s)}
            />
            <TimeInput
              label="结束"
              value={x.end_at}
              date={day.date}
              zone={day.timezone}
              change={(s) => change('end_at', s)}
            />
            {kind === 'fixed_events' && (
              <label>
                事项名称
                <input
                  value={x.title || ''}
                  onChange={(e) => change('title', e.target.value)}
                />
              </label>
            )}
            <button
              type="button"
              onClick={() =>
                setValue((v) => ({
                  ...v,
                  [kind]: (v[kind] || []).filter((_, j) => j !== i),
                }))
              }
            >
              移除此时段
            </button>
          </div>
        )
      })}
      <button
        type="button"
        onClick={() =>
          setValue((v) => ({
            ...v,
            [kind]: [
              ...(v[kind] || []),
              { start_at: at('18:00'), end_at: at('19:00'), title: '' },
            ],
          }))
        }
      >
        ＋添加时段
      </button>
    </fieldset>
  )
  return (
    <section className="s2-card">
      <h2>
        {day.date} · {times ? '可用时间与固定事项' : '任务与脑力投入'}
      </h2>
      {day.morning_done !== undefined && !day.active_plan_id && (
        <div className="s2-callout">
          <strong>
            今日目标 · {value.tasks.filter((t) => t.target_minutes > 0).length}{' '}
            项 · {value.tasks.reduce((n, t) => n + t.target_minutes, 0)} 分钟
          </strong>
          <p>
            按实际情况填写至少 3 项任务，今天合计至少 180
            分钟。
            {day.evening_test
              ? '今晚测试可只填晚间时段。请按实际情况调整时间，已过去的时间不计入可用时长。'
              : '上午和下午都要留出学习时间。'}
            没有截止时间可留空。
          </p>
        </div>
      )}
      <p>
        仅安排 {day.date} 当天。请把长期任务拆成今天要做的部分，例如“阅读第 1
        章”。填写今天的最晚完成时间，未完成的部分不会自动转到明天。
      </p>
      <StudyForm
        busy={busy}
        onSubmit={(e) => {
          e.preventDefault()
          if (!times) {
            setTimes(true)
            e.currentTarget.closest('section')?.scrollIntoView()
            return
          }
          save(value)
        }}
      >
        {times ? (
          <>
            {' '}
            {intervals('availability', '今天可用的时间')}
            {intervals('fixed_events', '固定事项、午休与不可用时间')}
            {day.morning_done !== undefined &&
              intervals(
                'preferred_free',
                '希望留空的时段（可选，必要时由你确认使用）',
              )}
            <div className="s2-actions">
              <button type="button" onClick={() => setTimes(false)}>
                返回修改任务
              </button>
              <button className="primary">保存任务与时间</button>
            </div>
          </>
        ) : (
          <>
            {' '}
            {value.tasks.map((t, i) => (
              <fieldset key={t.id}>
                <legend>任务 {i + 1}</legend>
                {day.morning_done !== undefined && !day.active_plan_id && (
                  <label className="s2-check">
                    <input
                      type="checkbox"
                      checked={!!t.carried_over}
                      onChange={(e) =>
                        patch(i, { carried_over: e.target.checked })
                      }
                    />
                    这是前一天未完成的任务
                  </label>
                )}
                <label>
                  任务名称
                  <input
                    required
                    value={t.title}
                    onChange={(e) => patch(i, { title: e.target.value })}
                  />
                </label>
                <div className="s2-grid">
                  <label>
                    这项任务还剩（分钟）
                    <input
                      required
                      type="number"
                      min="0"
                      max="1440"
                      value={t.remaining_minutes}
                      onChange={(e) =>
                        patch(i, { remaining_minutes: Number(e.target.value) })
                      }
                    />
                  </label>
                  <label>
                    今天打算完成（分钟）
                    <input
                      required
                      type="number"
                      min="0"
                      max="1440"
                      value={t.target_minutes}
                      onChange={(e) =>
                        patch(i, { target_minutes: Number(e.target.value) })
                      }
                    />
                  </label>
                  <TimeInput
                    label="今天最晚完成时间"
                    optional={day.morning_done !== undefined}
                    value={t.deadline_at}
                    date={day.date}
                    zone={day.timezone}
                    change={(s) => patch(i, { deadline_at: s })}
                  />
                  <label>
                    优先级
                    <select
                      required
                      value={t.priority || ''}
                      onChange={(e) =>
                        patch(i, { priority: Number(e.target.value) })
                      }
                    >
                      <option value="" disabled>
                        请选择
                      </option>
                      <option value={1}>低</option>
                      <option value={2}>中</option>
                      <option value={3}>高</option>
                    </select>
                  </label>
                  <label>
                    主观脑力投入（1 很低—5 很高）
                    <select
                      required
                      value={t.effort || ''}
                      onChange={(e) =>
                        patch(i, { effort: Number(e.target.value) })
                      }
                    >
                      <option value="" disabled>
                        请选择
                      </option>
                      {[1, 2, 3, 4, 5].map((n) => (
                        <option key={n}>{n}</option>
                      ))}
                    </select>
                  </label>
                </div>
                <div className="s2-choices">
                  {value.tasks
                    .filter((x) => x.id !== t.id)
                    .map((x) => (
                      <label key={x.id}>
                        <input
                          type="checkbox"
                          checked={t.depends_on.includes(x.id)}
                          onChange={(e) =>
                            patch(i, {
                              depends_on: e.target.checked
                                ? [...t.depends_on, x.id]
                                : t.depends_on.filter((id) => id !== x.id),
                            })
                          }
                        />
                        先完成：{x.title || '未命名任务'}
                      </label>
                    ))}
                </div>
                <button
                  disabled={
                    !!day.active_plan_id &&
                    day.setup?.tasks.some((x) => x.id === t.id)
                  }
                  type="button"
                  onClick={() =>
                    setValue((v) => ({
                      ...v,
                      tasks: v.tasks
                        .filter((x) => x.id !== t.id)
                        .map((x) => ({
                          ...x,
                          depends_on: x.depends_on.filter((id) => id !== t.id),
                        })),
                    }))
                  }
                >
                  移除此任务
                </button>
              </fieldset>
            ))}
            <div className="s2-actions">
              <button
                type="button"
                onClick={() =>
                  setValue((v) => ({ ...v, tasks: [...v.tasks, task()] }))
                }
              >
                ＋添加任务
              </button>
              <button
                className="primary"
                disabled={busy || !value.tasks.length}
              >
                下一步 · 填写时间
              </button>
            </div>
          </>
        )}
      </StudyForm>
    </section>
  )
}
export function PlanEditor({
  initial,
  day,
  busy,
  confirm,
}: {
  initial: PlanOutput
  day: Day
  busy: boolean
  confirm: (p: PlanOutput, reserved: boolean) => void
}) {
  const [value, setValue] = useState<PlanOutput>(structuredClone(initial))
  const reserved = [...value.blocks, ...value.breaks].some((b) =>
    day.setup?.preferred_free?.some(
      (w) =>
        Date.parse(w.start_at) < Date.parse(b.end_at) &&
        Date.parse(w.end_at) > Date.parse(b.start_at),
    ),
  )
  const at = iso(day.date + 'T18:00', day.timezone)
  return (
    <StudyForm
      busy={busy}
      onSubmit={(e) => {
        e.preventDefault()
        confirm(value, reserved)
      }}
    >
      <p>
        可以改时间、添加任务段或休息。确认时会核验时长、截止、依赖与冲突；通过后才生效。
      </p>
      <Timeline day={day} plan={value} />
      {reserved && (
        <label className="s2-warning s2-check">
          <input type="checkbox" required />
          这份安排使用了你希望留空的时段。请核对任务或休息的时间，确认允许使用后再提交。
        </label>
      )}
      {(['blocks', 'breaks'] as const).map((kind) => (
        <fieldset key={kind}>
          <legend>{kind === 'blocks' ? '任务工作段' : '休息段'}</legend>
          {(value[kind] || []).map((b, i) => (
            <div className="s2-grid" key={i}>
              {kind === 'blocks' && day.morning_done !== undefined && (
                <label className="s2-check">
                  <input
                    type="checkbox"
                    checked={!!value.blocks[i].locked}
                    onChange={(e) =>
                      setValue({
                        ...value,
                        blocks: value.blocks.map((x, j) =>
                          i === j ? { ...x, locked: e.target.checked } : x,
                        ),
                      })
                    }
                  />
                  锁定这段安排
                </label>
              )}
              {kind === 'blocks' && (
                <label>
                  任务
                  <select
                    value={'task_id' in b ? b.task_id : ''}
                    onChange={(e) =>
                      setValue((v) => ({
                        ...v,
                        blocks: v.blocks.map((x, j) =>
                          j === i ? { ...x, task_id: e.target.value } : x,
                        ),
                      }))
                    }
                  >
                    {day.setup?.tasks
                      .filter((t) => t.target_minutes > 0)
                      .map((t) => (
                        <option value={t.id} key={t.id}>
                          {t.title}
                        </option>
                      ))}
                  </select>
                </label>
              )}
              <TimeInput
                label="开始"
                value={b.start_at}
                date={day.date}
                zone={day.timezone}
                change={(s) =>
                  setValue((v) => ({
                    ...v,
                    [kind]: v[kind].map((x, j) =>
                      j === i ? { ...x, start_at: s } : x,
                    ),
                  }))
                }
              />
              <TimeInput
                label="结束"
                value={b.end_at}
                date={day.date}
                zone={day.timezone}
                change={(s) =>
                  setValue((v) => ({
                    ...v,
                    [kind]: v[kind].map((x, j) =>
                      j === i ? { ...x, end_at: s } : x,
                    ),
                  }))
                }
              />
              <button
                type="button"
                onClick={() =>
                  setValue((v) => ({
                    ...v,
                    [kind]: (v[kind] || []).filter((_, j) => j !== i),
                  }))
                }
              >
                移除此段
              </button>
              {kind === 'blocks' && (
                <>
                  <button
                    type="button"
                    disabled={
                      !(
                        Date.parse(b.end_at) - Date.parse(b.start_at) >=
                        1800000
                      )
                    }
                    onClick={() => {
                      const block = value.blocks[i]
                      const mid = DateTime.fromISO(b.start_at)
                        .setZone(day.timezone)
                        .plus({
                          minutes: Math.floor(
                            (Date.parse(b.end_at) - Date.parse(b.start_at)) /
                              120000,
                          ),
                        })
                        .toISO({ suppressMilliseconds: true })!
                      const blocks = value.blocks.slice()
                      blocks.splice(
                        i,
                        1,
                        { ...block, end_at: mid },
                        { ...block, start_at: mid },
                      )
                      setValue({ ...value, blocks })
                    }}
                  >
                    拆分此段
                  </button>
                  {value.blocks.some(
                    (x) =>
                      x.task_id === value.blocks[i].task_id &&
                      Date.parse(x.start_at) === Date.parse(b.end_at),
                  ) && (
                    <button
                      type="button"
                      onClick={() => {
                        const next = value.blocks.find(
                          (x) =>
                            x.task_id === value.blocks[i].task_id &&
                            Date.parse(x.start_at) === Date.parse(b.end_at),
                        )!
                        setValue({
                          ...value,
                          blocks: value.blocks
                            .map((x, j) =>
                              j === i ? { ...x, end_at: next.end_at } : x,
                            )
                            .filter((x) => x !== next),
                        })
                      }}
                    >
                      合并相邻段
                    </button>
                  )}
                </>
              )}
            </div>
          ))}
          <button
            type="button"
            onClick={() =>
              setValue((v) => ({
                ...v,
                [kind]: [
                  ...(v[kind] || []),
                  {
                    start_at: at,
                    end_at: iso(day.date + 'T18:15', day.timezone),
                    ...(kind === 'blocks'
                      ? {
                          task_id:
                            day.setup?.tasks.find((t) => t.target_minutes > 0)
                              ?.id || '',
                        }
                      : {}),
                  },
                ],
              }))
            }
          >
            ＋添加{kind === 'blocks' ? '任务段' : '休息'}
          </button>
        </fieldset>
      ))}
      <button className="primary" disabled={busy}>
        核验并确认这份计划
      </button>
    </StudyForm>
  )
}
