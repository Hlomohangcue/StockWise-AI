export function formatSaleTimestamp(value) {
  const date = new Date(value)
  if (!Number.isFinite(date.getTime())) return 'Timestamp unavailable'
  return new Intl.DateTimeFormat('en-LS', {
    dateStyle: 'medium',
    timeStyle: 'short',
    timeZone: 'Africa/Maseru',
  }).format(date)
}

export function formatSaleMoney(value) {
  const match = /^(\d+)(?:\.(\d+))?$/.exec(String(value))
  if (!match) return 'LSL —'
  const whole = match[1].replace(/\B(?=(\d{3})+(?!\d))/g, ',')
  const fraction = (match[2] || '').padEnd(2, '0')
  return `LSL ${whole}.${fraction}`
}
