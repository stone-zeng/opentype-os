export const GUIDE_COPY = {
  'intro.hint': 'Type to start your own session.',
  'guide.paused': 'Paused. Edit freely or continue.',
  'ch01.title': 'Shell',
  'ch01.runEcho': 'Press Enter to run echo hello.',
  'ch01.editHello': 'Change “hello” with the arrow keys or in Source.',
  'ch01.editHelloDone': 'The font replays the line as you edit.',
  'ch01.runCalc': 'Press Enter to run calc 3 + 2.',
  'ch01.done': 'Try files and history next.',
  'ch02.title': 'Files & History',
  'ch02.rewind': 'Set HIST to 1 to replay the first command.',
  'ch02.restore': 'Return HIST to 33 to replay both commands.',
  'ch02.editFirst': 'Change “hi” in Source and watch cat f.',
  'ch02.editFirstDone': 'The second command reads your edit.',
  'ch02.done': 'Finish to return to your own session.',
} as const

export type GuideCopyKey = keyof typeof GUIDE_COPY
