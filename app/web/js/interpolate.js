export const lerp = (a, b, f) => a + (b - a) * f;

const upper = (grid, t) => {
  let lo = 1;
  let hi = grid.length - 1;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (grid[mid].t_hours < t) lo = mid + 1;
    else hi = mid;
  }
  return lo;
};

export function at(grid, series, t) {
  if (!grid.length || !series.length) return 0;
  const last = grid.length - 1;
  if (t <= grid[0].t_hours) return series[0];
  if (t >= grid[last].t_hours) return series[last];
  const i = upper(grid, t);
  const a = grid[i - 1].t_hours;
  const b = grid[i].t_hours;
  return lerp(series[i - 1], series[i], (t - a) / (b - a));
}

export function nearestIndex(grid, t) {
  if (!grid.length) return 0;
  const last = grid.length - 1;
  if (t <= grid[0].t_hours) return 0;
  if (t >= grid[last].t_hours) return last;
  const i = upper(grid, t);
  return t - grid[i - 1].t_hours <= grid[i].t_hours - t ? i - 1 : i;
}

export const finalOf = (series) => (series.length ? series[series.length - 1] : 0);
