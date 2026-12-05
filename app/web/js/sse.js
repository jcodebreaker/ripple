import { api } from './api.js';
import { EVENT_TYPES, failureOutcome, isNew, isTerminal, nextStep, outcomeOf, parseEvent } from './sse-parse.js';

class RunStream {
  constructor(runId, after, onEvent, onGone) {
    Object.assign(this, { runId, lastSeq: after, onEvent, onGone });
    Object.assign(this, { source: null, closed: false, timer: null, attempt: 0, progressed: false });
  }

  close() {
    this.closed = true;
    clearTimeout(this.timer);
    if (this.source) this.source.close();
  }

  receive(message) {
    const ev = parseEvent(message.data);
    if (this.closed || !ev || ev.run_id !== this.runId || !isNew(this.lastSeq, ev)) return;
    Object.assign(this, { lastSeq: ev.seq, progressed: true, attempt: 0 });
    this.onEvent(ev);
    if (isTerminal(ev)) this.close();
  }

  async retry() {
    const outcome = await api.run(this.runId).then(outcomeOf, failureOutcome);
    if (this.closed) return;
    const step = nextStep(outcome, this.attempt, this.progressed);
    if (step.stop) {
      this.close();
      if (step.gone) this.onGone();
      return;
    }
    this.attempt += 1;
    this.timer = setTimeout(() => this.connect(), step.delay);
  }

  connect() {
    if (this.closed) return;
    this.progressed = false;
    const source = new EventSource(api.eventsUrl(this.runId, this.lastSeq));
    this.source = source;
    EVENT_TYPES.forEach((type) => source.addEventListener(type, (message) => this.receive(message)));
    source.addEventListener('error', () => {
      if (this.closed) return;
      source.close();
      this.retry();
    });
  }
}

export function openStream(runId, after, onEvent, onGone = () => {}) {
  const stream = new RunStream(runId, after, onEvent, onGone);
  stream.connect();
  return { close: () => stream.close(), lastSeq: () => stream.lastSeq };
}
