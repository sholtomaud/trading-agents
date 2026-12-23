/** What the simulations pages show, for an assistant (page-context.ts): simulated numbers are labelled as such. */
import type { PageContext, PageNumber, SimBatchDetail, SimReplay, Simulations } from '../../../contract/types.ts';
import type { ContextPart } from './page-context.ts';
import { batchStatus, costsText, endingText, outcomeTiles, safetyText, type Frame, type SimTile } from './sim-view.ts';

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

export function replayPart(r: SimReplay, tiles: SimTile[], f: Frame): ContextPart {
  return {
    title: `Simulation ${r.batch}, run ${r.n}`,
    numbers: tiles.map(number),
    links: [link(`Simulation ${r.batch}`, `/simulations/${r.batch}`)],
    notes: [SIMULATED, `The replay is at day ${f.day} of ${r.days}.`, ...(f.over ? [endingText(r)] : [])],
  };
}
