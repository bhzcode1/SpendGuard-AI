import { describe, expect, it } from "vitest";
import { daysUntil, formatBytes, formatMoney } from "./api";

describe("web utility helpers", () => {
  it("formats INR and USD currencies cleanly", () => {
    expect(formatMoney(118000, "INR")).toContain("1,18,000");
    expect(formatMoney(249.5, "USD")).toBe("$249.50");
    expect(formatMoney(null, "INR")).toBe("—");
  });

  it("formats file sizes", () => {
    expect(formatBytes(512)).toBe("512 B");
    expect(formatBytes(2048)).toBe("2.0 KB");
    expect(formatBytes(2 * 1024 * 1024)).toBe("2.00 MB");
  });

  it("calculates days until upcoming date", () => {
    const d = new Date();
    d.setDate(d.getDate() + 10);
    const iso = d.toISOString().slice(0, 10);
    expect(daysUntil(iso)).toBeGreaterThanOrEqual(9);
    expect(daysUntil(iso)).toBeLessThanOrEqual(11);
    expect(daysUntil(null)).toBeNull();
  });
});
