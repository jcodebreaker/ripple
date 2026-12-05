const keyOf = (runId, version) => `${runId ?? ''}\u0000${version ?? ''}`;

export function createSlotCache() {
  let key = keyOf(null, null);
  let values = new Map();
  return {
    view(runId, version) {
      const next = keyOf(runId, version);
      if (next !== key) {
        key = next;
        values = new Map();
      }
      return values;
    },
    put(runId, version, vid, value) {
      if (keyOf(runId, version) === key) values.set(vid, value);
    },
  };
}
