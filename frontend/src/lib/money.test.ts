import { describe, expect, it } from "vitest";
import { formatPhp, formatPhpShort, parsePhp } from "./money";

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

describe("parsePhp", () => {
  it("reads amounts as people type them", () => {
    expect(["1,234.50", "₱1234.5", " 12 ", "0.29", "1.15"].map(parsePhp)).toEqual([123450, 123450, 1200, 29, 115]);
  });
  it("refuses what isn't an amount", () => {
    expect(["", "abc", "1,23", "1.234,50", "-5", "1.005"].map(parsePhp)).toEqual([null, null, null, null, null, null]);
  });
});
