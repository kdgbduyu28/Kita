import { ApiError, ServerWakingError } from "./client";

const WAKING_RETRIES = 5;

/** Retry policy for reads: wait out a waking server, retry other server errors twice, never a 4xx. */
export function shouldRetry(count: number, error: Error): boolean {
  if (error instanceof ServerWakingError) return count < WAKING_RETRIES;
  return !(error instanceof ApiError && error.status < 500) && count < 2;
}

/** 5, 10, 20, 30, 30 s while waking, or longer if the server asked (up to 2 min); else 1, 2 s. */
export function retryDelay(count: number, error: Error): number {
  if (!(error instanceof ServerWakingError)) return 1000 * 2 ** count;
  const seconds = Math.max(Math.min(5 * 2 ** count, 30), error.retryAfterSeconds ?? 0);
  return Math.min(seconds, 120) * 1000;
}
