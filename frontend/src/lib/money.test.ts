import { describe, expect, it } from "vitest";
import { formatPhp, formatPhpShort } from "./money";

describe("formatPhp", () => {
  it("matches the backend's vectors", () => {
    expect(formatPhp(123450)).toBe("₱1,234.50");
    expect(formatPhp(-5)).toBe("-₱0.05");
    expect(formatPhp(0)).toBe("₱0.00");
    expect(formatPhp(123456789)).toBe("₱1,234,567.89");
  });
  it("shortens for axes", () => {
    expect(formatPhpShort(12_000_000)).toBe("₱120k");
    expect(formatPhpShort(-250_000_000)).toBe("-₱2.5M");
  });
});
