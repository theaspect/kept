// Dates and times as this PC's clock shows them (the user, 2026-12-24: "always show date local everywhere"). kept stores
// UTC (ISO with +00:00, or Unix seconds); every page converts here, never by slicing the stored string.
const pad = n => String(n).padStart(2, '0');

const moment = value => {
  if (value === null || value === undefined || value === '') return null;
  const d = typeof value === 'number' ? new Date(value * 1000) : new Date(value);
  return Number.isNaN(d.getTime()) ? null : d;
};

// '2026-12-24' in local time; '' when there is none
export const localDay = value => {
  const d = moment(value);
  return d ? `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}` : (value ? String(value).slice(0, 10) : '');
};

// '2026-12-24 11:35' in local time
export const localTime = value => {
  const d = moment(value);
  return d ? `${localDay(d.getTime() / 1000)} ${pad(d.getHours())}:${pad(d.getMinutes())}` : (value ? String(value) : '');
};
