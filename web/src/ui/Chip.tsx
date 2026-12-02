import type { ReactNode } from 'react'
import { SEV_WORD, type Severity } from '../lib'

export type SrcKind = 'rule' | 'you' | 'ai' | 'market'
export type ChipStatus = 'default' | 'edited' | 'stale'

/** A small word chip; pass exactly one of the kinds. Colour only repeats the word, so a chip always carries text.
 * - verdict: 'cheap' (green) | 'dear' (amber) | 'fix' (red) | '' (neutral): "Below bear FV", "Above bull FV"
 * - src: who a number comes from: rules (blue), you (highlighter), AI (purple, dashed), the market (amber)
 * - sev: a severity word with its mark; the word defaults to High / Medium / Low / Clear / Not tested
 * - status: an input's state: Default, Edited ("Yours"), Stale */
export function Chip({ verdict, src, sev, status, title, children }: {
  verdict?: 'cheap' | 'dear' | 'fix' | ''; src?: SrcKind; sev?: Severity; status?: ChipStatus; title?: string; children?: ReactNode
}) {
  const cls = sev != null ? `sev ${sev}` : src != null ? `srcw ${src}` : verdict != null ? `vd ${verdict}`.trim() : `chip-s ${status ?? 'default'}`
  return <span className={cls} title={title}>{children ?? (sev != null ? SEV_WORD[sev] : null)}</span>
}

/** A severity: always a word, the colour only repeats it. */
export const Sev = ({ level }: { level: Severity }) => <Chip sev={level} />
/** Where a number comes from, in words: rules (blue), yours (yellow highlighter), AI (purple), the market (ochre). */
export const Src = ({ kind, children }: { kind: SrcKind; children: ReactNode }) => <Chip src={kind}>{children}</Chip>
