import { useState } from 'react'
import type { Bootstrap } from './types'

type EntryProps = {
  protocol: Bootstrap['protocol']['value']
  researcher: boolean
  intro: boolean
  readConsent: () => void
  busy: boolean
  enroll: (p: Record<string, unknown>) => void
}

export function StudyEntry({
  protocol,
  researcher,
  intro,
  readConsent,
  busy,
  enroll,
}: EntryProps) {
  const days =
    protocol.status === 'formal' && 'total_days' in protocol
      ? protocol.total_days
      : null
  if (days !== 1 && days !== 4) {
    return (
      <section className="s2-card" role="status">
        {researcher ? (
          <>
            <h1>研究者工作台</h1>
            <p>点击上方“研究者”，为参与者分配账号或查看已有分配。</p>
          </>
        ) : (
          <>
            <h1>请等待研究者完成账号分配</h1>
            <p>
              分配完成后，本页会自动更新。如果已收到通知但页面没有变化，请刷新页面或联系研究者核对账号。
            </p>
          </>
        )}
      </section>
    )
  }
  if (intro) {
    return (
      <section className="s2-card">
        <h1>{days === 1 ? '今天的学习安排与体验' : '欢迎参加学习计划研究'}</h1>
        <p>
          {days === 1
            ? '本次研究只需参加 1 个学习日。请在约定日期，用当天的真实任务安排学习。'
            : `接下来的 ${days} 个学习日，请用当天的真实任务安排学习。约定的学习日可以不连续。`}
          你可以修改计划，也可以决定是否采用建议。
        </p>
        <div className="s2-example">
          早上 · 安排当天的学习，约 10 分钟
          <br />
          白天 · 每段任务结束时更新进度
          <br />
          晚上 · 回顾当天，约 3 分钟
        </div>
        <p>请确认已登录研究者分配给你的账号。</p>
        <button className="primary" onClick={readConsent}>
          阅读参与说明
        </button>
      </section>
    )
  }
  return (
    <>
      <Enroll key={days} days={days} busy={busy} enroll={enroll} />
      <a href="/api/auth/signout">暂不参加</a>
    </>
  )
}

function Enroll({
  days,
  busy,
  enroll,
}: Pick<EntryProps, 'busy' | 'enroll'> & { days: 1 | 4 }) {
  const [consent, setConsent] = useState(false)
  return (
    <section className="s2-card">
      <h2>学习计划研究知情同意书</h2>
      <p>
        我们希望了解人们如何安排真实学习任务，以及如何使用和评价计划建议。请先阅读以下说明，再决定是否参加。
      </p>
      <h3>你需要做什么</h3>
      <p>
        本次研究共 {days} 个学习日。{days > 1 && '学习日可以不连续。'}
        请先填写背景与工作习惯，确认学习日期，绑定飞书并确认测试私信。学习日早上约用
        10
        分钟填写当天任务、核对并确认计划。每段任务结束时更新进度，按提示回答问题、评价建议。晚间约用
        3 分钟回顾当天。访谈时间另行约定。
      </p>
      <h3>我们会记录什么</h3>
      <p>
        研究团队会按参与编号分析背景问卷、任务和时间、计划及修改、进度、状态、评分、文字回答、操作时间、模型请求与结果、提醒和提交记录。系统使用飞书账号标识关联提醒，绑定信息不包含在研究导出文件中。
      </p>
      <h3>模型处理与可能的不便</h3>
      <p>
        系统会将生成建议所需的任务、工作偏好、进度及相关回答发送给外部 AI
        服务。模型可能理解有误，请自行核对。请使用概括性的任务名称，避免填写姓名、联系方式、他人隐私或保密材料。
      </p>
      <p>
        飞书私信可能打断学习，回答问题可能让你感到不适。你可以跳过状态问题，也可以拒绝采用建议。
      </p>
      <h3>自愿参加与退出</h3>
      <p>
        你可以选择暂不参加。参加后，可在页面下方选择“退出研究”，停止后续采集与提醒。退出时解除飞书绑定，已提交的研究记录不会自动删除。如需了解保存期限、申请处理已提交资料或有其他疑问，请通过邀请你参加研究的渠道联系研究者，确认后再决定是否参加。
      </p>
      <label className="s2-check">
        <input
          type="checkbox"
          checked={consent}
          onChange={(e) => setConsent(e.target.checked)}
        />
        我已阅读并理解以上说明，自愿参加本次研究
      </label>
      <button
        className="primary"
        disabled={busy || !consent}
        onClick={() =>
          enroll({
            consent,
            timezone: Intl.DateTimeFormat().resolvedOptions().timeZone,
          })
        }
      >
        同意并填写背景信息
      </button>
    </section>
  )
}
