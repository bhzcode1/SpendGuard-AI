import { describe, expect, it } from "vitest";
import { getActiveReturns, getActiveWarranties } from "./deadlines";

function isoOffset(days: number): string {
  const d = new Date();
  d.setDate(d.getDate() + days);
  return d.toISOString().slice(0, 10);
}

describe("deadline filtering helpers", () => {
  it("excludes duplicate and expired invoices from active warranties and sorts soonest first", () => {
    const items = [
      { id: "later", is_duplicate: false, warranty_expiry: isoOffset(90) },
      { id: "dup", is_duplicate: true, warranty_expiry: isoOffset(30) },
      { id: "expired", is_duplicate: false, warranty_expiry: isoOffset(-5) },
      { id: "missing", is_duplicate: false, warranty_expiry: null },
      { id: "soon", is_duplicate: false, warranty_expiry: isoOffset(20) },
    ];

    expect(getActiveWarranties(items).map((x) => x.id)).toEqual(["soon", "later"]);
  });

  it("excludes duplicate and expired invoices from active return windows and sorts soonest first", () => {
    const items = [
      { id: "later", is_duplicate: false, return_deadline: isoOffset(14) },
      { id: "dup", is_duplicate: true, return_deadline: isoOffset(4) },
      { id: "expired", is_duplicate: false, return_deadline: isoOffset(-2) },
      { id: "missing", is_duplicate: false, return_deadline: null },
      { id: "soon", is_duplicate: false, return_deadline: isoOffset(3) },
    ];

    expect(getActiveReturns(items).map((x) => x.id)).toEqual(["soon", "later"]);
  });
});
