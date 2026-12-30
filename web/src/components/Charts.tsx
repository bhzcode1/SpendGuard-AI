import { formatMoney } from "../api";

export function RadialGauge({
  percent,
  size = 54,
  strokeWidth = 5.5,
  color = "var(--primary)",
  trackColor = "var(--border)",
  label,
}: {
  percent: number;
  size?: number;
  strokeWidth?: number;
  color?: string;
  trackColor?: string;
  label?: string;
}) {
  const clamped = Math.max(0, Math.min(100, percent));
  const r = (size - strokeWidth) / 2;
  const c = 2 * Math.PI * r;
  const offset = c * (1 - clamped / 100);
  return (
    <div style={{ position: "relative", width: size, height: size, flexShrink: 0 }}>
      <svg
        width={size}
        height={size}
        viewBox={`0 0 ${size} ${size}`}
        style={{ transform: "rotate(-90deg)", display: "block" }}
        role="img"
        aria-label={label ? `${label}: ${Math.round(clamped)}%` : `${Math.round(clamped)}%`}
      >
        <circle cx={size / 2} cy={size / 2} r={r} fill="none" stroke={trackColor} strokeWidth={strokeWidth} />
        <circle
          cx={size / 2}
          cy={size / 2}
          r={r}
          fill="none"
          stroke={color}
          strokeWidth={strokeWidth}
          strokeLinecap="round"
          strokeDasharray={c}
          strokeDashoffset={offset}
          style={{ transition: "stroke-dashoffset 0.7s cubic-bezier(0.22, 1, 0.36, 1)" }}
        />
      </svg>
      <span
        style={{
          position: "absolute",
          inset: 0,
          display: "grid",
          placeItems: "center",
          fontSize: size <= 48 ? 10 : 11,
          fontWeight: 600,
          fontFamily: "var(--font-mono)",
          color: "inherit",
        }}
      >
        {Math.round(clamped)}%
      </span>
    </div>
  );
}

export function MonthlySpendChart({
  data,
  currency,
}: {
  data: { month: string; amount: number }[];
  currency: string;
}) {
  if (!data.length) {
    return (
      <div className="empty-state" style={{ padding: "36px 12px" }}>
        <p>Upload receipts with purchase dates to visualize monthly spending trends.</p>
      </div>
    );
  }
  const maxVal = Math.max(...data.map((d) => d.amount), 1);
  const peakIdx = data.reduce((best, cur, idx) => (cur.amount > data[best].amount ? idx : best), 0);
  const w = 680;
  const h = 228;
  const padL = 78;
  const padR = 22;
  const padT = 28;
  const padB = 34;
  const innerW = w - padL - padR;
  const innerH = h - padT - padB;
  const slot = innerW / data.length;
  const barW = Math.min(40, Math.max(14, slot * 0.42));

  const points = data.map((d, idx) => {
    const x = padL + idx * slot + slot / 2;
    const y = padT + innerH - (d.amount / maxVal) * innerH;
    return { x, y, ...d };
  });

  const linePath = points.map((p, i) => `${i === 0 ? "M" : "L"} ${p.x.toFixed(1)} ${p.y.toFixed(1)}`).join(" ");
  const areaPath =
    points.length > 1
      ? `${linePath} L ${points[points.length - 1].x.toFixed(1)} ${(padT + innerH).toFixed(1)} L ${points[0].x.toFixed(1)} ${(padT + innerH).toFixed(1)} Z`
      : "";

  return (
    <svg
      viewBox={`0 0 ${w} ${h}`}
      style={{ width: "100%", height: "auto", display: "block" }}
      role="img"
      aria-label="Monthly spending trend chart"
    >
      <defs>
        <linearGradient id="sgAreaGrad" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stopColor="var(--accent)" stopOpacity="0.28" />
          <stop offset="100%" stopColor="var(--accent)" stopOpacity="0.02" />
        </linearGradient>
      </defs>

      {[0, 0.5, 1].map((t) => {
        const y = padT + innerH * (1 - t);
        return (
          <g key={t}>
            <line x1={padL} y1={y} x2={w - padR} y2={y} stroke="var(--border)" strokeDasharray={t === 0 ? "" : "3 3"} />
            <text
              x={padL - 10}
              y={y + 4}
              textAnchor="end"
              fill="var(--text-muted)"
              fontSize="10.5"
              fontFamily="var(--font-mono)"
            >
              {t === 0 ? "0" : formatMoney(Math.round(maxVal * t), currency).replace(/\.00$/, "")}
            </text>
          </g>
        );
      })}

      {areaPath && <path d={areaPath} fill="url(#sgAreaGrad)" />}

      {points.map((p, idx) => {
        const bh = Math.max(4, (p.amount / maxVal) * innerH);
        const isPeak = idx === peakIdx;
        return (
          <g key={p.month}>
            <rect
              x={p.x - barW / 2}
              y={p.y}
              width={barW}
              height={bh}
              rx="6"
              fill={isPeak ? "var(--primary)" : "var(--primary)"}
              opacity={isPeak ? 0.96 : 0.62}
            >
              <title>
                {p.month}: {formatMoney(p.amount, currency)}
              </title>
            </rect>
            <text
              x={p.x}
              y={h - 12}
              textAnchor="middle"
              fill={isPeak ? "var(--text)" : "var(--text-muted)"}
              fontWeight={isPeak ? "600" : "400"}
              fontSize="10.5"
              fontFamily="var(--font-mono)"
            >
              {p.month.slice(2)}
            </text>
          </g>
        );
      })}

      {points.length > 1 && (
        <path d={linePath} fill="none" stroke="var(--accent)" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
      )}

      {points.map((p, idx) => {
        const isPeak = idx === peakIdx;
        return (
          <g key={`dot-${p.month}`}>
            <circle
              cx={p.x}
              cy={p.y}
              r={isPeak ? 4.5 : 3}
              fill={isPeak ? "var(--accent)" : "var(--surface)"}
              stroke={isPeak ? "var(--surface)" : "var(--accent)"}
              strokeWidth="2"
            />
            {isPeak && (
              <g>
                <rect
                  x={Math.min(w - padR - 86, Math.max(padL, p.x - 43))}
                  y={Math.max(4, p.y - 24)}
                  width="86"
                  height="18"
                  rx="9"
                  fill="var(--sidebar-bg)"
                />
                <text
                  x={Math.min(w - padR - 43, Math.max(padL + 43, p.x))}
                  y={Math.max(16, p.y - 11.5)}
                  textAnchor="middle"
                  fill="var(--sidebar-text)"
                  fontSize="9.5"
                  fontFamily="var(--font-mono)"
                  fontWeight="500"
                >
                  {formatMoney(Math.round(p.amount), currency).replace(/\.00$/, "")}
                </text>
              </g>
            )}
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
  showShare = false,
}: {
  items: { amount: number; count?: number; [k: string]: unknown }[];
  currency: string;
  labelKey: string;
  showShare?: boolean;
}) {
  if (!items.length) {
    return <p className="card-sub" style={{ padding: "14px 0" }}>No spending data recorded yet.</p>;
  }
  const maxVal = Math.max(...items.map((i) => i.amount), 1);
  const total = Math.max(items.reduce((s, i) => s + i.amount, 0), 1);
  return (
    <div className="stack" style={{ gap: 12 }}>
      {items.slice(0, 7).map((item) => {
        const share = Math.round((item.amount / total) * 100);
        return (
          <div key={String(item[labelKey])} style={{ display: "grid", gap: 5 }}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline", gap: 10, fontSize: 13 }}>
              <span style={{ minWidth: 0, flex: 1, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", fontWeight: 500 }}>
                {String(item[labelKey])}
                {item.count ? (
                  <span style={{ marginLeft: 6, fontSize: 11, color: "var(--text-muted)", fontFamily: "var(--font-mono)" }}>
                    {item.count}x
                  </span>
                ) : null}
              </span>
              <span className="tabular" style={{ flexShrink: 0, fontWeight: 600, whiteSpace: "nowrap", fontFamily: "var(--font-mono)", fontSize: 12.2 }}>
                {formatMoney(item.amount, currency)}
                {showShare && (
                  <span style={{ marginLeft: 6, color: "var(--text-muted)", fontWeight: 400 }}>{share}%</span>
                )}
              </span>
            </div>
            <div className="bar-track" style={{ height: 7 }}>
              <div
                className="bar-fill"
                style={{
                  width: `${Math.max(4, (item.amount / maxVal) * 100)}%`,
                  background: "linear-gradient(90deg, var(--primary), var(--accent))",
                }}
              />
            </div>
          </div>
        );
      })}
    </div>
  );
}
