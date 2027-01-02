import type { AxisTag, ControlGroupId } from './controls'

export interface QuickExample {
  readonly id: string
  readonly label: string
  readonly description: string
  readonly command: string
  readonly axes?: Readonly<Partial<Record<AxisTag, number>>>
  readonly openGroup?: ControlGroupId
}

export const QUICK_EXAMPLES: readonly QuickExample[] = [
  {
    id: 'bad-apple',
    label: 'Bad Apple!!',
    description: '2,191-frame pixel video in the font',
    command: '$play bad-apple;',
    openGroup: 'video',
  },
  {
    id: 'dino-404',
    label: '404 Dino',
    description: 'Offline browser 404 dinosaur (CURY to jump, TIME to scroll)',
    command: '$chrome nope.xyz;',
    axes: { CURY: 245, TIME: 750 },
  },
  {
    id: 'brainfuck',
    label: 'Brainfuck',
    description: 'Run a Brainfuck program outputting A',
    command: '$write p ++++++++[>++++++++<-]>+.;bf p;',
  },
  {
    id: 'quantum-ghz',
    label: 'Quantum GHZ',
    description: 'Three-qubit GHZ entangled state circuit',
    command: '$qc h0 c01 c12;',
  },
  {
    id: 'ocr',
    label: 'OCR',
    description: 'Read a digit bitmap (8) and edit row 4 to flip it to 0',
    command: '$glyph A 3C42423C42423C00;ocr A;edit A;row 4 .#....#.;ocr;',
  },
]
