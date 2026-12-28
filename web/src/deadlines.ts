import { daysUntil } from "./api";
import type { ReceiptSummary } from "./types";

type WarrantyCandidate = Pick<ReceiptSummary, "is_duplicate" | "warranty_expiry">;
type ReturnCandidate = Pick<ReceiptSummary, "is_duplicate" | "return_deadline">;

/** Return non-duplicate receipts with active (today or future) warranties, soonest first. */
export function getActiveWarranties<T extends WarrantyCandidate>(receipts: readonly T[]): T[] {
  return receipts
    .filter((r) => !r.is_duplicate && r.warranty_expiry && (daysUntil(r.warranty_expiry) ?? -1) >= 0)
    .sort((a, b) => (a.warranty_expiry || "").localeCompare(b.warranty_expiry || ""));
}

/** Return non-duplicate receipts with active (today or future) return windows, soonest first. */
export function getActiveReturns<T extends ReturnCandidate>(receipts: readonly T[]): T[] {
  return receipts
    .filter((r) => !r.is_duplicate && r.return_deadline && (daysUntil(r.return_deadline) ?? -1) >= 0)
    .sort((a, b) => (a.return_deadline || "").localeCompare(b.return_deadline || ""));
}
