// Counts for people (units.py's rules in the browser): at a glance where the eye scans, exact in the tip.
// A count at a glance, as units.short says it: '950', '2.9k', '47k', '1.2M' (the user, 2026-12-23: "38,000 should be
// human readable 38k like everywhere"); the exact one, 38,883, goes in its tip
export const exact = n => (n || 0).toLocaleString('en-US');
export const short = n => {
  for (const [limit, unit] of [[1e6, 'M'], [1e3, 'k']]) {
    if (Math.abs(n) >= limit) {
      const value = n / limit;
      return `${(Math.abs(value) < 10 ? value.toFixed(1) : value.toFixed(0)).replace(/\.0$/, '')}${unit}`;
    }
  }
  return exact(n);
};
// '375k messages', '1 message': with its word; `exactly` the same with the whole number, for the tip
export const brief = (n, word) => `${short(n)} ${word}${n === 1 ? '' : 's'}`;
export const exactly = (n, word) => `${exact(n)} ${word}${n === 1 ? '' : 's'}`;
