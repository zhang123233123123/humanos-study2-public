/**
 * Participant interface language. Only what the participant sees is translated; stored answers keep their
 * Chinese values and the prompts sent to the model stay in Chinese, so both languages produce the same data.
 */
export type Lang = 'zh' | 'en'

export const LANG_KEY = 'humanos_parta_lang'

export function storedLang(): Lang {
  try {
    return localStorage.getItem(LANG_KEY) === 'en' ? 'en' : 'zh'
  } catch {
    return 'zh'
  }
}
export function rememberLang(lang: Lang) {
  try {
    localStorage.setItem(LANG_KEY, lang)
  } catch {
    // Browser storage can be unavailable; the language is also stored in the session.
  }
}

/** Pick the string for the current language. */
export function pick(lang: Lang) {
  return (zh: string, en: string) => (lang === 'en' ? en : zh)
}

/** English for content that comes from the task materials and the Profile questionnaire. */
const EN: Record<string, string> = {
  // task materials (S1)
  课程学习日: 'Course study day',
  模拟学习日: 'Simulated study day',
  '根据提供的案例与笔记完成简短分析，包含构思、撰写和检查。':
    'Write a short analysis based on the case and notes provided, including planning, writing and checking.',
  '完成练习、核对答案并标记疑问。':
    'Do the exercises, check the answers and mark any questions.',
  '阅读指定内容，记录关键概念。':
    'Read the assigned material and note the key concepts.',
  '观看可暂停的讲解，记录疑问。':
    'Watch a lecture you can pause and note your questions.',
  '将已学概念整理成问答卡片。':
    'Turn concepts you have learned into question-and-answer flashcards.',
  已有其他安排: 'Other commitments',
  '已有其他安排，不可用': 'Other commitments, unavailable',
  阅读课程章节: 'Read course chapter',
  完成课程练习: 'Do course exercises',
  观看课程录像: 'Watch lecture recording',
  撰写课程分析: 'Write course analysis',
  整理复习卡片: 'Make review flashcards',
  '阅读指定章节，记录 3 个关键概念及简短解释。':
    'Read the assigned chapter and note 3 key concepts with short explanations.',
  '完成一组已学内容的练习题，并标记尚不确定的题目。':
    'Complete a set of exercises on material already covered and mark the ones you are unsure about.',
  '观看一段可暂停的课程录像，记录 2 个不理解的问题。':
    'Watch a lecture recording (you can pause it) and note 2 questions you do not understand.',
  '依据单独提供的材料撰写约 1000 字课程分析。共 100 分钟，已包含提纲、撰写、检查与修改，不需要为这些环节另加时间。':
    'Write a course analysis of about 1000 words based on the materials provided. 100 minutes in total, including outlining, writing, checking and revising; no extra time is needed for these steps.',
  '将之前已学的概念整理成 10 张问答卡片。':
    'Turn concepts you have already learned into 10 question-and-answer flashcards.',
  高: 'High',
  中: 'Medium',
  低: 'Low',
  午休: 'Lunch break',
  '午休，不可用': 'Lunch break, unavailable',
  固定事项: 'Fixed event',
  // Profile questionnaire
  工作时段: 'Time of day',
  任务顺序: 'Task order',
  工作块与拆分: 'Work blocks and splitting',
  休息: 'Breaks',
  集中或交替: 'Focus or alternate',
  '在有时间的情况下，你通常在哪些时段最适合做费脑的任务？（多选）':
    'When you have the time, at which times of day are you usually best at mentally demanding tasks?',
  '你通常觉得哪些时段更适合做简单或机械的任务？（多选，可跳过）':
    'At which times of day do you usually find simple or routine tasks fit better?',
  '早上（8 点前）': 'Early morning (before 8)',
  '上午（8 到 12 点）': 'Morning (8 to 12)',
  '午饭后（12 到 14 点）': 'After lunch (12 to 14)',
  '下午（14 到 18 点）': 'Afternoon (14 to 18)',
  '傍晚（18 到 20 点）': 'Early evening (18 to 20)',
  '晚上（20 到 23 点）': 'Evening (20 to 23)',
  '深夜（23 点后）': 'Late night (after 23)',
  '当几项任务的截止和重要性差不多时，你希望系统先安排哪一类？':
    'When several tasks have similar deadlines and importance, which kind would you like the system to schedule first?',
  比较费脑的先做: 'More demanding tasks first',
  '比较轻松的先做（例如先用轻松任务热身）':
    'Lighter tasks first (for example, warming up with an easy task)',
  '安排学习计划时，你通常希望同一项任务一次安排多久？请选择最接近你平时偏好的时长。':
    'When planning your study, how long do you usually want one task to be scheduled at a time? Please choose the length closest to your usual preference.',
  '15 分钟': '15 minutes',
  '30 分钟': '30 minutes',
  '45 分钟': '45 minutes',
  '60 分钟': '60 minutes',
  '75 分钟': '75 minutes',
  '90 分钟': '90 minutes',
  其他时长: 'Other length',
  '你希望系统一次给你安排多长的连续学习？':
    'How long should one continuous study block be?',
  '30 分钟以内': 'Under 30 minutes',
  '30 到 60 分钟': '30 to 60 minutes',
  '60 到 90 分钟': '60 to 90 minutes',
  '90 分钟以上': 'Over 90 minutes',
  '比这个时长更长的任务，你希望系统怎样安排？':
    'For a task longer than that, how should the system schedule it?',
  '拆成几段，分开安排': 'Split it into parts scheduled apart',
  '尽量一次排完，可以比平时长一些':
    'Do it in one go if possible, even if longer than usual',
  '你希望系统怎样安排休息？': 'How should the system handle breaks?',
  在计划里排好休息时间: 'Schedule breaks in the plan',
  '不用排固定休息，需要时我自己休息':
    'No fixed breaks; I will take breaks when I need them',
  '一次休息你希望多长？': 'How long should one break be?',
  '5 分钟左右': 'About 5 minutes',
  '10 到 15 分钟': '10 to 15 minutes',
  '20 分钟以上': '20 minutes or more',
  '当几项任务的截止和重要性差不多时，你希望系统怎样安排？':
    'When several tasks have similar deadlines and importance, how should the system arrange them?',
  '一段时间集中做一项，告一段落再换':
    'Focus on one task for a while, then switch when it reaches a natural stop',
  在几项任务之间适度交替推进: 'Alternate between several tasks',
  // background options (stored in Chinese)
  本科生: 'Bachelor student',
  硕士研究生: 'Master student',
  博士研究生: 'PhD student',
  其他: 'Other',
  从不: 'Never',
  很少: 'Rarely',
  有时: 'Sometimes',
  经常: 'Often',
  几乎每天: 'Almost every day',
  脑中安排: 'In my head',
  纸笔: 'Pen and paper',
  待办清单: 'To-do list',
  日历: 'Calendar',
  'AI 工具': 'AI tools',
  不做计划: 'I do not plan',
}

/** Translate a content string when the interface is in English; unknown strings pass through. */
export function tr(lang: Lang, zh: string) {
  return lang === 'en' ? (EN[zh] ?? zh) : zh
}

/** Backend messages are Chinese; in English show a short English message instead. */
export function errorText(lang: Lang, message: string, status?: number) {
  if (lang !== 'en' || !/[一-鿿]/.test(message)) return message
  if (message.includes('这个编号已经有记录'))
    return 'This participant number has already been used. Please do not start again; ask the researcher to check your number.'
  if (message.includes('参与者编号'))
    return 'Please enter the participant number the researcher gave you (letters and numbers).'
  if (message.includes('自动保存失败'))
    return 'Autosave failed. Please check your connection and continue.'
  return `Something went wrong${status ? ` (${status})` : ''}. Please tell the researcher.`
}
