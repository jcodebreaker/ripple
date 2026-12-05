import { readFileSync } from 'node:fs';

const FIXTURE = new URL('../fixtures/run_nvda.jsonl', import.meta.url);

export const fixtureText = () => readFileSync(FIXTURE, 'utf8');

export const fixtureEvents = () => fixtureText().split('\n').filter(Boolean).map((line) => JSON.parse(line));

export const snapshots = () => fixtureEvents().filter((e) => e.event.type === 'sim.snapshot').map((e) => e.event.snapshot);

export const finalSnapshot = () => snapshots().at(-1);
