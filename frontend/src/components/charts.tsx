import { Area, AreaChart, Bar, BarChart, CartesianGrid, Cell, ComposedChart, Line, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { inr, toNum } from "../lib/format";

const axisInr = (v: number) => (v >= 1e7 ? `${(v / 1e7).toFixed(1)}Cr` : v >= 1e5 ? `${(v / 1e5).toFixed(1)}L` : v >= 1e3 ? `${(v / 1e3).toFixed(0)}K` : `${v}`);

export const PALETTE = ["#22d3ee", "#3b82f6", "#a78bfa", "#34d399", "#fbbf24", "#fb7185", "#94a3b8", "#2dd4bf"];
const axis = { stroke: "#4a5361", fontSize: 11, tickLine: false, axisLine: false };

function Tip({ active, payload, label }: any) {
  if (!active || !payload?.length) return null;
  return (
    <div className="rounded-lg border border-ink-600 bg-ink-800/95 px-3 py-2 text-xs shadow-xl backdrop-blur">
      {label && <p className="mb-1 text-ink-400">{label}</p>}
      {payload.filter((p: any) => p.value != null).map((p: any) => (
        <p key={p.dataKey} className="num flex items-center gap-2">
          <span className="size-2 rounded-full" style={{ background: p.color || p.payload?.fill }} />
          <span className="text-ink-300">{p.name}</span><span className="ml-auto font-medium text-ink-100">{inr(p.value)}</span>
        </p>
      ))}
    </div>
  );
}

export function SpendBars({ data, height = 240 }: { data: { label: string; total: any; gst?: any }[]; height?: number }) {
  const d = data.map((x) => ({ ...x, total: toNum(x.total), gst: toNum(x.gst) }));
  return (
    <ResponsiveContainer width="100%" height={height}>
      <BarChart data={d} margin={{ top: 8, right: 4, left: 0, bottom: 0 }}>
        <defs>
          <linearGradient id="barG" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stopColor="#22d3ee" stopOpacity={0.95} /><stop offset="100%" stopColor="#3b82f6" stopOpacity={0.45} /></linearGradient>
        </defs>
        <CartesianGrid vertical={false} stroke="#232932" strokeDasharray="3 3" />
        <XAxis dataKey="label" {...axis} />
        <YAxis {...axis} width={44} tickFormatter={axisInr} />
        <Tooltip content={<Tip />} cursor={{ fill: "rgb(255 255 255 / 0.03)" }} />
        <Bar dataKey="total" name="Purchases" fill="url(#barG)" radius={[6, 6, 0, 0]} maxBarSize={34} animationDuration={900} />
      </BarChart>
    </ResponsiveContainer>
  );
}

export function Sparkline({ data, height = 64 }: { data: { total: any }[]; height?: number }) {
  const d = data.map((x, i) => ({ i, v: toNum(x.total) }));
  return (
    <ResponsiveContainer width="100%" height={height}>
      <AreaChart data={d} margin={{ top: 4, right: 0, left: 0, bottom: 0 }}>
        <defs><linearGradient id="spk" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stopColor="#22d3ee" stopOpacity={0.35} /><stop offset="100%" stopColor="#22d3ee" stopOpacity={0} /></linearGradient></defs>
        <Area type="monotone" dataKey="v" stroke="#22d3ee" strokeWidth={2} fill="url(#spk)" animationDuration={1100} dot={false} />
      </AreaChart>
    </ResponsiveContainer>
  );
}

export function Donut({ data, height = 200 }: { data: { name: string; value: number }[]; height?: number }) {
  return (
    <ResponsiveContainer width="100%" height={height}>
      <PieChart>
        <Pie data={data} dataKey="value" nameKey="name" innerRadius="62%" outerRadius="92%" paddingAngle={2} stroke="none" animationDuration={900}>
          {data.map((_, i) => <Cell key={i} fill={PALETTE[i % PALETTE.length]} />)}
        </Pie>
        <Tooltip content={<Tip />} />
      </PieChart>
    </ResponsiveContainer>
  );
}

export function ForecastChart({ history, forecast, height = 280 }: { history: { period: string; amount: number }[]; forecast: any[]; height?: number }) {
  const rows: any[] = history.map((h) => ({ period: h.period, actual: h.amount }));
  if (rows.length && forecast.length) rows[rows.length - 1].predicted = rows[rows.length - 1].actual;
  forecast.forEach((f) => rows.push({ period: f.period, predicted: f.predicted_amount, band: [f.lower_bound, f.upper_bound] }));
  return (
    <ResponsiveContainer width="100%" height={height}>
      <ComposedChart data={rows} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
        <CartesianGrid vertical={false} stroke="#232932" strokeDasharray="3 3" />
        <XAxis dataKey="period" {...axis} />
        <YAxis {...axis} width={44} tickFormatter={axisInr} />
        <Tooltip content={<Tip />} />
        <Area dataKey="band" name="Likely range" stroke="none" fill="#3b82f6" fillOpacity={0.15} animationDuration={900} />
        <Line dataKey="actual" name="Actual" stroke="#22d3ee" strokeWidth={2.2} dot={{ r: 2.5 }} animationDuration={900} />
        <Line dataKey="predicted" name="Forecast (estimate)" stroke="#a78bfa" strokeWidth={2} strokeDasharray="6 4" dot={{ r: 3 }} animationDuration={900} />
      </ComposedChart>
    </ResponsiveContainer>
  );
}
