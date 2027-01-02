/** What the simulations pages show, for an assistant (page-context.ts): simulated numbers are labelled as such. */
import type { PageContext, PageNumber, SimBatchDetail, SimReplay, Simulations, StudyDetail, StudyPay } from '../../../contract/types.ts';
import type { ContextPart } from './page-context.ts';
import { money } from './format.ts';
import { agentsText, statement, studyNote, studyStatus, studyTitle } from './study-view.ts';
import { payAnswer } from './study-pay.ts';
import { batchStatus, costsText, endingText, outcomeTiles, picks, safetyText, type Frame, type SimTile } from './sim-view.ts';

const SIMULATED = 'Simulated money on made-up markets: how the fund behaves, never a result of the fund.';

const number = (t: SimTile): PageNumber => ({ label: `${t.label} (simulated)`, value_text: t.value, value: null, unit: null, kind: 'simulated', glossary: null });
const link = (label: string, href: string): PageContext['links'][number] => ({ label, href });

export function simulationsPart(s: Simulations): ContextPart {
  return {
    links: s.batches.map((b) => link(`Simulation ${b.id}`, `/simulations/${b.id}`)),
    notes: [SIMULATED, costsText(s).text, ...s.batches.slice(0, 5).map((b) => `Simulation ${b.id}: ${batchStatus(b)}${b.outcome ? ` ${safetyText(b.outcome, b.plan.days)}` : ''}`)],
  };
}

export function batchPart(b: SimBatchDetail): ContextPart {
  return {
    title: `Simulation ${b.id}`,
    numbers: b.outcome ? outcomeTiles(b.outcome, b.plan.days).map(number) : [],
    links: b.runs.filter((r) => r.summary).map((r) => link(`Run ${r.n}`, `/simulations/${b.id}/${r.n}`)),
    notes: [SIMULATED, batchStatus(b), ...(b.outcome ? [safetyText(b.outcome, b.plan.days)] : [])],
  };
}

export function studyPart(s: StudyDetail, pay: StudyPay | null = null): ContextPart {
  const o = s.outcome;
  return {
    title: studyTitle(s),
    numbers: o ? outcomeTiles(o, s.plan.days).map(number) : [],
    links: o ? picks(o).map((p) => link(`${p.label} fund`, `/simulations/many/${s.id}/${p.n}`)) : [],
    notes: [SIMULATED, studyStatus(s), ...(o ? [safetyText(o, s.plan.days)] : []), pay?.funds ? payAnswer(pay) : '', agentsText(s), studyNote(s),
      ...statement(s).map((r) => `${r.label}: ${money(r.average, { signed: r.kind !== 'start' && r.kind !== 'total' })} in the average fund`)].filter(Boolean),
  };
}

export function replayPart(r: SimReplay, tiles: SimTile[], f: Frame, study?: { title: string; up: string }): ContextPart {
  return {
    title: study?.title ?? `Simulation ${r.batch}, run ${r.n}`,
    numbers: tiles.map(number),
    links: [study ? link('All its funds', study.up) : link(`Simulation ${r.batch}`, `/simulations/${r.batch}`)],
    notes: [SIMULATED, `The replay is at day ${f.day} of ${r.days}.`, ...(f.over ? [endingText(r)] : [])],
  };
}
