// Render the actual client components with synthetic records, no user sessions or network.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const ts = require('typescript')
const React = require('react')
const { renderToStaticMarkup: render } = require('react-dom/server')
for (const ext of ['.ts', '.tsx'])
  require.extensions[ext] = (mod, file) => {
    const code = ts.transpileModule(fs.readFileSync(file, 'utf8'), {
      compilerOptions: {
        module: ts.ModuleKind.CommonJS,
        target: ts.ScriptTarget.ES2022,
        jsx: ts.JsxEmit.ReactJSX,
      },
    }).outputText
    mod._compile(code, file)
  }
const {
  Dates,
  Evening,
  BlindChoices,
} = require('../src/components/study2/formal')
const { StudyEntry } = require('../src/components/study2/entry')
const { ProgressForm } = require('../src/components/study2/questions')
const { PlanEditor, SetupForm } = require('../src/components/study2/plan')
const { Calendar } = require('../src/components/study2/calendar')
const date = '2026-12-09'
const at = (hour) => date + 'T' + String(hour).padStart(2, '0') + ':00:00+08:00'
const block = { start_at: at(9), end_at: at(10), task_id: 'a' }
const task = {
  id: 'a',
  title: '阅读',
  remaining_minutes: 60,
  target_minutes: 60,
  priority: 2,
  effort: 3,
  deadline_at: '',
  depends_on: [],
}
const setup = {
  availability: [{ start_at: at(9), end_at: at(17) }],
  fixed_events: [],
  tasks: [task],
}
const plan = { blocks: [block], breaks: [], explanation: '' }
const node = { ...block, id: 'node', status: 'pending' }
const day = {
  id: 'day',
  status: 'active',
  date,
  timezone: 'Asia/Shanghai',
  setup,
  active_plan_id: 'confirmed',
  nodes: [node],
  can_report_state: false,
  morning_done: true,
}
const show = (Component, p = {}) =>
  render(React.createElement(Component, { busy: false, day, plan, node, ...p }))
const unassigned = { status: 'unassigned' }
for (const protocol of [
  unassigned,
  { status: 'draft', total_days: 3 },
  { status: 'pilot', total_days: 3 },
  { status: 'formal', total_days: 3 },
]) {
  for (const intro of [true, false]) {
    const waiting = show(StudyEntry, { protocol, intro })
    assert.match(waiting, /请等待研究者完成账号分配/)
    assert.doesNotMatch(
      waiting,
      /天|学习日|实验|研究者工作台|参与说明|同意|<button/,
    )
  }
}
assert.match(
  show(StudyEntry, { protocol: unassigned, researcher: true }),
  /研究者工作台/,
)
for (const count of [1, 4]) {
  const protocol = { status: 'formal', total_days: count }
  const welcome = show(StudyEntry, { protocol, intro: true })
  const consent = show(StudyEntry, { protocol, intro: false })
  assert.match(welcome, /阅读参与说明/)
  assert.match(consent, /知情同意书/)
  assert.match(consent, /<button[^>]*disabled/)
  for (const view of [welcome, consent]) {
    assert.ok(view.includes(count + ' 个学习日'))
    assert.equal(view.includes('可以不连续'), count === 4)
    assert.doesNotMatch(
      view,
      /预实验|主实验|补充实验|B1|B2|连续自然日|3 天|3 个学习日/,
    )
  }
  assert.equal(
    (show(Dates, { count, today: date }).match(/type="date"/g) || []).length,
    count,
  )
}
assert.match(show(ProgressForm), /今天不再做这项/)
assert.doesNotMatch(show(Calendar), /更新状态/)
assert.match(
  show(Calendar, { day: { ...day, can_report_state: true } }),
  /更新状态/,
)
assert.match(show(PlanEditor, { initial: plan }), /锁定这段安排/)
assert.match(
  show(SetupForm, { day: { ...day, active_plan_id: null } }),
  /180 分钟/,
)
const emptyDay = { ...day, active_plan_id: null, setup: null }
const normalSetup = show(SetupForm, { day: emptyDay })
assert.match(normalSetup, /上午和下午/)
assert.doesNotMatch(normalSetup, /今晚测试/)
const eveningSetup = show(SetupForm, { day: { ...emptyDay, evening_test: true } })
assert.match(eveningSetup, /今晚测试/)
assert.match(eveningSetup, /180 分钟/)
assert.doesNotMatch(eveningSetup, /上午和下午/)
assert.match(show(Evening), /与我当时的实际状态相匹配/)
assert.doesNotMatch(show(Evening), /但它没有问/)
const html = show(BlindChoices, {
  comparison: {
    phase: 'initial',
    options: { A: plan, B: plan, C: plan, D: plan },
    ratings: {},
  },
})
assert.match(html, /安排 D/)
assert.match(html, /阅读/)
assert.doesNotMatch(html, /AI-native|Task-only|HumanOS|supplement|B1|B2/)
assert.match(
  show(BlindChoices, {
    comparison: { phase: 'update', options: { A: plan }, ratings: {} },
  }),
  /跳过本次选择/,
)
console.log('Study 2 component rendering checks passed')
