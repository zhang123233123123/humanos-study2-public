import { useState } from 'react'
import { StudyForm } from './form'
import type { Bootstrap, Mutate } from './types'

export function Background({ busy, save }: { busy: boolean; save: Mutate }) {
  const [methods, set] = useState<string[]>([])
  return (
    <section className="s2-card">
      <h2>背景信息</h2>
      <p>请按平时的情况回答。这些问题只需填写一次。</p>
      <StudyForm
        busy={busy}
        onSubmit={(e) => {
          e.preventDefault()
          const f = new FormData(e.currentTarget)
          save('background', {
            stage: f.get('stage'),
            major: f.get('major'),
            frequency: f.get('frequency'),
            methods,
          })
        }}
      >
        <label>
          1. 目前的学历阶段
          <select required name="stage" defaultValue="">
            <option value="" disabled>
              请选择
            </option>
            {['本科生', '硕士研究生', '博士研究生', '其他'].map((x) => (
              <option key={x}>{x}</option>
            ))}
          </select>
        </label>
        <label>
          2. 专业方向
          <input required maxLength={120} name="major" />
        </label>
        <label>
          3. 平时做学习计划的频率
          <select required name="frequency" defaultValue="">
            <option value="" disabled>
              请选择
            </option>
            {['从不', '很少', '有时', '经常', '几乎每天'].map((x) => (
              <option key={x}>{x}</option>
            ))}
          </select>
        </label>
        <fieldset>
          <legend>4. 平时如何做计划（可多选）</legend>
          <div className="s2-choices">
            {[
              '脑中安排',
              '纸笔',
              '待办清单',
              '日历',
              'AI 工具',
              '其他',
              '不做计划',
            ].map((x) => (
              <label key={x}>
                <input
                  type="checkbox"
                  checked={methods.includes(x)}
                  onChange={({ target }) =>
                    set(
                      !target.checked
                        ? methods.filter((v) => v !== x)
                        : x === '不做计划'
                          ? [x]
                          : [...methods.filter((v) => v !== '不做计划'), x],
                    )
                  }
                />
                {x}
              </label>
            ))}
          </div>
        </fieldset>
        <button className="primary" disabled={!methods.length}>
          保存并填写工作方式
        </button>
      </StudyForm>
    </section>
  )
}

export function Binding({
  data,
  busy,
  mutate,
}: {
  data: Bootstrap
  busy: boolean
  mutate: Mutate
}) {
  const [code, set] = useState('')
  const status = data.binding?.status
  const expired = Date.parse(data.binding?.expires_at || '') <= Date.now()
  return (
    <section className="s2-card">
      <h2>飞书提醒</h2>
      {!data.feishu_configured ? (
        <p role="alert">提醒服务暂不可用，请联系研究者。</p>
      ) : status === 'confirmed' ? (
        <p>已确认收到测试私信。每段任务到点还没有更新时，你会收到一次提醒。</p>
      ) : status === 'bound' ? (
        <>
          <p>
            已绑定。请先发送测试私信，在飞书打开消息中的链接，再回到这里确认。若已发送，请直接查看飞书。
          </p>
          <div className="s2-actions">
            <button disabled={busy} onClick={() => mutate('feishu/test', {})}>
              发送一条测试私信
            </button>
            <button
              className="primary"
              disabled={busy}
              onClick={() => mutate('feishu/confirm-test', {})}
            >
              我已在飞书收到测试并打开链接
            </button>
          </div>
        </>
      ) : (
        <>
          <ol>
            <li>生成绑定码，10 分钟内有效。</li>
            <li>
              在飞书搜索「HumanOS研究助手」，把包含 BIND
              的整行文字发送到与它的单聊。
            </li>
            <li>回到这里，等待页面自动更新。绑定后还需要测试私信。</li>
          </ol>
          {code && !expired && (
            <p className="s2-code">
              <code>{code}</code>
            </p>
          )}
          {status === 'awaiting_message' && (
            <p>
              {expired
                ? '绑定码已过期，请重新生成。'
                : '等待机器人收到绑定码。重新生成会使旧码失效。'}
            </p>
          )}
          <button
            className="primary"
            disabled={busy}
            onClick={async () => {
              const r = await mutate('feishu/binding', {})
              if (r) set(String(r.code))
            }}
          >
            生成一次性绑定码
          </button>
        </>
      )}
      <p className="s2-muted">
        如果没有收到私信，请核对飞书账号和手机通知权限，或联系研究者。
      </p>
    </section>
  )
}

export function Instructions({
  busy,
  next,
}: {
  busy: boolean
  next: () => void
}) {
  return (
    <section className="s2-card">
      <h2>一天怎么进行？</h2>
      <h3>早上 · 约 10 分钟</h3>
      <p>填写真实任务和可用时间。初稿可以改，确认后才按这份安排提醒你。</p>
      <h3>白天 · 每段结束时</h3>
      <p>
        完成、暂停或换任务时，打开日历点“更新进度”。如果还在做，填还需要多少分钟。提前上报就不用等提醒。
      </p>
      <p className="s2-example">
        例如，今天安排读 45 分钟，读完这段后今天的阅读任务还需要 60
        分钟。请选择“已完成这段任务”，整项剩余填 60 分钟。
      </p>
      <p>按页面提示回答问题。如有状态题，你可以跳过。建议可修改或不采用。</p>
      <h3>晚上 · 约 3 分钟</h3>
      <p>提交每日回顾后停止当天提醒。如有下次安排，请在约定日期填写新任务。</p>
      <button disabled={busy} className="primary" onClick={next}>
        我已了解，进入每日安排
      </button>
    </section>
  )
}
