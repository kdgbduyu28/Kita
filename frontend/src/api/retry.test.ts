import { expect, it } from "vitest";
import { ApiError, ServerWakingError } from "./client";
import { retryDelay, shouldRetry } from "./retry";

it("waits out a waking server, but not a 4xx", () => {
  expect(shouldRetry(4, new ServerWakingError(502))).toBe(true);
  expect(shouldRetry(5, new ServerWakingError(429))).toBe(false);
  expect(shouldRetry(0, new ApiError(404, "not found"))).toBe(false);
  expect(shouldRetry(0, new ApiError(429, "too many"))).toBe(false);
  expect(shouldRetry(1, new ApiError(500, "oops"))).toBe(true);
});

it("backs off, and waits longer when the server asks", () => {
  expect(retryDelay(0, new ServerWakingError(502))).toBe(5_000);
  expect(retryDelay(4, new ServerWakingError(502))).toBe(30_000);
  expect(retryDelay(0, new ServerWakingError(429, 45))).toBe(45_000);
  expect(retryDelay(0, new ServerWakingError(429, 9_999))).toBe(120_000);
  expect(retryDelay(1, new ApiError(500, "oops"))).toBe(2_000);
});
