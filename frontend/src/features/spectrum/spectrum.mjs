export function spectrum(text) {
  const rows = text.trim().split(/\r?\n/);
  if (/^(wavelength|nm|波长)/i.test(rows[0])) rows.shift();
  if (rows.length < 2 || rows.length > 4096) return null;
  const points = [];
  let peak = 0;
  for (const row of rows) {
    const pair = row.trim().split(/\s*[,;]\s*|\s+/);
    if (pair.length !== 2 || pair.some(v => !/^\d*\.?\d+(e[+-]?\d+)?$/i.test(v))) return null;
    const [x, y] = pair.map(Number);
    if (x < 380 || x > 780 || x <= points.at(-1)?.[0] || !Number.isFinite(y)) return null;
    if (y > peak) peak = y;
    points.push([x, y]);
  }
  if (!peak) return null;
  return { points, peak, wavelength: points.find(p => p[1] === peak)[0] };
}
