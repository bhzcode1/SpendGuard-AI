import { formatMoney } from "../api";

export function MonthlySpendChart({
  data,
  currency,
}: {
  data: { month: string; amount: number }[];
  currency: string;
}) {
  if (!data.length) {
    return (
      <div className="empty-state" style={{ padding: "28px 12px" }}>
        <p>Upload receipts with purchase dates to visualize monthly spending trends.</p>
      </div>
    );
  }
  const maxVal = Math.max(...data.map((d) => d.amount), 1);
  const w = 640;
  const h = 190;
  const padL = 42;
  const padR = 16;
  const padT = 18;
  const padB = 34;
  const innerW = w - padL - padR;
  const innerH = h - padT - padB;
  const barW = Math.min(38, Math.max(12, innerW / Math.max(data.length, 1) - 10));

  return (
    <svg viewBox={`0 0 ${w} ${h}`} style={{ width: "100%", height: "auto", display: "block" }} role="img" aria-label="Monthly spending chart">
      {[0, 0.5, 1].map((t) => {
        const y = padT + innerH * (1 - t);
        return (
          <g key={t}>
            <line x1={padL} y1={y} x2={w - padR} y2={y} stroke="var(--border)" strokeDasharray="3 3" />
            <text x={padL - 8} y={y + 4} textAnchor="end" fill="var(--text-muted)" fontSize="10.5">
              {t === 0 ? "0" : formatMoney(Math.round(maxVal * t), currency).replace(/\.00$/, "")}
            </text>
          </g>
        );
      })}
      {data.map((d, idx) => {
        const slot = innerW / data.length;
        const x = padL + idx * slot + (slot - barW) / 2;
        const bh = Math.max(3, (d.amount / maxVal) * innerH);
        const y = padT + innerH - bh;
        return (
          <g key={d.month}>
            <rect x={x} y={y} width={barW} height={bh} rx="4" fill="var(--primary)">
              <title>
                {d.month}: {formatMoney(d.amount, currency)}
              </title>
            </rect>
            <text x={x + barW / 2} y={h - 12} textAnchor="middle" fill="var(--text-muted)" fontSize="10.5">
              {d.month.slice(2)}
            </text>
          </g>
        );
      })}
    </svg>
  );
}

export function HorizontalBreakdown({
  items,
  currency,
  labelKey,
}: {
  items: { amount: number; count?: number; [k: string]: unknown }[];
  currency: string;
  labelKey: string;
}) {
  if (!items.length) {
    return <p className="card-sub" style={{ padding: "14px 0" }}>No spending data recorded yet.</p>;
  }
  const maxVal = Math.max(...items.map((i) => i.amount), 1);
  return (
    <div className="stack" style={{ gap: 11 }}>
      {items.slice(0, 7).map((item) => (
        <div className="bar-row" key={String(item[labelKey])}>
          <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", fontWeight: 500 }}>
            {String(item[labelKey])}
          </span>
          <div className="bar-track">
            <div className="bar-fill" style={{ width: `${Math.max(4, (item.amount / maxVal) * 100)}%` }} />
          </div>
          <span className="tabular" style={{ textAlign: "right", fontWeight: 600 }}>
            {formatMoney(item.amount, currency)}
          </span>
        </div>
      ))}
    </div>
  );
}
