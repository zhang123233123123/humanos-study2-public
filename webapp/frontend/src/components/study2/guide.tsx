'use client'
import { useEffect, useState } from 'react'

const steps = [
  {
    title: '准备参加',
    text: '填写背景和工作方式，完成飞书私信测试，再阅读操作示例。准备完成后，请在约定的日期开始。',
  },
  {
    title: '安排今天',
    text: '填写任务，进入下一步设置可用时间和固定事项。保存后生成初稿，核对时间和休息。只有确认后的安排才会生效。',
  },
  {
    title: '更新进度',
    text: '在日历选择已经开始的任务段，或通过飞书提醒进入。请区分整项任务的剩余时间和今天计划完成的时间。',
  },
  {
    title: '结束今天',
    text: '晚上打开每日回顾，核对实际完成情况。提交后停止当天提醒。如有后续安排，请按约定参加。',
  },
]

export function Study2Guide({ close }: { close: () => void }) {
  const [index, setIndex] = useState(0)
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (e.key === 'Escape') close()
    }
    window.addEventListener('keydown', key)
    return () => window.removeEventListener('keydown', key)
  }, [close])
  return (
    <div data-study2-guide>
      <aside
        className="s2-guide-card"
        role="dialog"
        aria-label="操作指引"
        aria-live="polite"
      >
        <h2>{steps[index].title}</h2>
        <p>{steps[index].text}</p>
        <div className="s2-actions">
          <button onClick={close}>关闭指引</button>
          <button disabled={index === 0} onClick={() => setIndex((i) => i - 1)}>
            上一步
          </button>
          <button
            className="primary"
            onClick={() =>
              index === steps.length - 1 ? close() : setIndex((i) => i + 1)
            }
          >
            {index === steps.length - 1 ? '完成指引' : '下一步'}
          </button>
        </div>
      </aside>
    </div>
  )
}
