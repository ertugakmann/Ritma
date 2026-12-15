const decimal = new Intl.NumberFormat("en-GB", { maximumFractionDigits: 2 });
const oneDecimal = new Intl.NumberFormat("en-GB", { maximumFractionDigits: 1 });

/** "1 session", "2.4 sessions". */
export function formatSessions(value: number): string {
  return `${oneDecimal.format(value)} ${value === 1 ? "session" : "sessions"}`;
}

/** Bar label for a session count. */
export function formatSessionsShort(value: number): string {
  return oneDecimal.format(value);
}

/** "12,500 kg": thousands separated, up to two decimals (the API's precision), never rounded further. */
export function formatVolume(kg: number): string {
  return `${decimal.format(kg)} kg`;
}

/** "850", "12.5k", "1.2M": a compact bar label (written out, as Intl's compact "m" reads as metres). */
export function formatVolumeShort(kg: number): string {
  if (kg < 1000) return oneDecimal.format(kg);
  const thousands = Math.round(kg / 100) / 10;
  if (thousands < 1000) return `${oneDecimal.format(thousands)}k`;
  return `${oneDecimal.format(Math.round(kg / 100_000) / 10)}M`;
}

/** "45 min", "1 h 30 min", "<1 min". Whole minutes; zero is "0 min". */
export function formatDuration(seconds: number): string {
  if (seconds <= 0) return "0 min";
  const minutes = Math.round(seconds / 60);
  if (minutes === 0) return "<1 min";
  if (minutes < 60) return `${minutes} min`;
  const hours = Math.floor(minutes / 60);
  const rest = minutes % 60;
  return rest === 0 ? `${hours} h` : `${hours} h ${rest} min`;
}

/** Compact bar label: "45m", "1.5h". */
export function formatDurationShort(seconds: number): string {
  if (seconds <= 0) return "0";
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return `${minutes}m`;
  return `${oneDecimal.format(Math.round(seconds / 360) / 10)}h`;
}
