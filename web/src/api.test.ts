import { describe, expect, it } from "vitest";
import { daysUntil, formatBytes, formatMoney, resolveApiBaseUrl } from "./api";

describe("web utility helpers", () => {
  it("normalizes VITE_API_BASE_URL cleanly", () => {
    expect(resolveApiBaseUrl(undefined)).toBe("/api/v1");
    expect(resolveApiBaseUrl("")).toBe("/api/v1");
    expect(resolveApiBaseUrl("  ")).toBe("/api/v1");
    expect(resolveApiBaseUrl("https://spendguard-api.onrender.com")).toBe(
      "https://spendguard-api.onrender.com/api/v1"
    );
    expect(resolveApiBaseUrl("https://spendguard-api.onrender.com///")).toBe(
      "https://spendguard-api.onrender.com/api/v1"
    );
    expect(resolveApiBaseUrl("https://api.example.com/api/v1/")).toBe(
      "https://api.example.com/api/v1"
    );
  });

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
