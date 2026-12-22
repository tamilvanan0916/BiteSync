import {
  ResponsiveContainer,
  BarChart,
  Bar,
  LineChart,
  Line,
  CartesianGrid,
  Tooltip,
  XAxis,
  YAxis,
  Legend,
} from "recharts";
import { useState } from "react";
import { formatPaise as money } from "../utils/currency";
import { shop, meals, pct } from "./catalog";
import { metrics, scenario } from "./analysis";
function Plot({
  title,
  rows,
  keys,
  currency = false,
  horizontal = false,
  line = false,
}) {
  const Chart = line ? LineChart : BarChart,
    Mark = line ? Line : Bar;
  const fmt = (n) => (currency ? money(n) : n);
  const labels = { type: "category", dataKey: "label", tick: { fontSize: 11 } };
  const scale = {
    type: "number",
    allowDecimals: false,
    tickFormatter: fmt,
    tick: { fontSize: 11 },
  };
  return (
    <section className="chart">
      <h3>{title}</h3>
      {!rows.length ? (
        <p>No eligible results for these filters.</p>
      ) : (
        <ResponsiveContainer width="100%" height={275}>
          <Chart
            data={rows}
            layout={horizontal ? "vertical" : "horizontal"}
            margin={{ left: 6, right: 14, bottom: 12 }}
          >
            <CartesianGrid stroke="#f0e8e0" strokeDasharray="4 4" />
            <XAxis {...(horizontal ? scale : labels)} tick={{ fontSize: 10 }} />
            <YAxis
              width={horizontal ? 108 : currency ? 80 : 32}
              {...(horizontal ? labels : scale)}
            />
            <Tooltip
              formatter={fmt}
              labelFormatter={(v, p) => p[0]?.payload.full || v}
            />
            <Legend wrapperStyle={{ fontSize: 12 }} />
            {keys.map((k, i) => (
              <Mark
                key={k}
                dataKey={k}
                isAnimationActive={false}
                fill={i ? "#146748" : "#e85d04"}
                stroke={i ? "#146748" : "#e85d04"}
              />
            ))}
          </Chart>
        </ResponsiveContainer>
      )}
    </section>
  );
}
export function Charts({ orders, patterns }) {
  if (!orders.length)
    return <section>No completed baskets in this segment.</section>;
  const buckets = (f) =>
    [...new Set(orders.map(f))]
      .sort()
      .map((label) => [label, orders.filter((o) => f(o) === label)]);
  const months = buckets((o) => new Date(o.date).toISOString().slice(0, 7)).map(
    ([label, os]) => ({
      label,
      "Combo orders": metrics(os).comboCount,
      Savings: metrics(os).saved,
    }),
  );
  const restaurants = buckets((o) => o.rid).map(([id, os]) => ({
    label: shop(id).name.split(" ")[0],
    full: shop(id).name,
    "Combo GOV": metrics(os).gross,
    "Ordinary GOV": os
      .filter((o) => !o.comboId)
      .reduce((s, o) => s + o.value, 0),
  }));
  const top = [...patterns]
    .sort((a, b) => b.frequency - a.frequency)
    .slice(0, 5)
    .map((c) => {
      const names = c.ids.map(
        (id) => shop(c.rid).menu.find((i) => i.id === id).name,
      );
      return {
        label: names.map((n) => n.split(" ")[0]).join(" + "),
        full:
          names.join(" + ") +
          " · " +
          c.campus +
          " · " +
          (c.size === 1 ? "Solo" : "Group"),
        Baskets: c.frequency,
      };
    });
  return (
    <div className="plots">
      <Plot
        title="Most frequent food combinations"
        horizontal
        rows={top}
        keys={["Baskets"]}
      />
      <Plot
        title="Campus demand by time"
        rows={meals.map((label) => ({
          label,
          Orders: orders.filter((o) => o.meal === label).length,
        }))}
        keys={["Orders"]}
      />
      <Plot
        title="Combo adoption by month"
        rows={months}
        keys={["Combo orders"]}
        line
      />
      <Plot
        title="Group size distribution · people (p)"
        rows={buckets((o) => o.size)
          .sort(([a], [b]) => a - b)
          .map(([label, os]) => ({ label: label + "p", Orders: os.length }))}
        keys={["Orders"]}
      />
      <Plot
        title="Estimated student savings by month"
        rows={months}
        keys={["Savings"]}
        currency
        line
      />
      <Plot
        title="Restaurant performance"
        rows={restaurants}
        keys={["Combo GOV", "Ordinary GOV"]}
        currency
      />
    </div>
  );
}
export function Calculator() {
  const [values, set] = useState([10000, 12, 14, 270, 310, 5000]);
  const fields = [
    "Monthly eligible sessions",
    "Existing conversion %",
    "Proposed conversion %",
    "Existing AOV ₹",
    "Proposed AOV ₹",
    "Extra promotions ₹",
  ];
  const ceiling = (i) => (i === 1 || i === 2 ? 100 : 1000000);
  const valid = values.every(
    (v, i) =>
      v !== "" &&
      Number(v) >= 0 &&
      Number(v) <= ceiling(i) &&
      (i !== 0 || Number.isInteger(Number(v))),
  );
  const s = scenario(values.map(Number));
  return (
    <section>
      <h2>Business impact</h2>
      <strong>Illustrative business scenario — adjustable assumptions</strong>
      <div className="filters">
        {fields.map((f, i) => (
          <label key={f}>
            {f}
            <input
              type="number"
              min="0"
              max={ceiling(i)}
              step={i ? 0.01 : 1}
              value={values[i]}
              onChange={(e) =>
                set(values.map((v, j) => (i === j ? e.target.value : v)))
              }
            />
          </label>
        ))}
      </div>
      {valid ? (
        <>
          <div className="kpis">
            {Object.entries({
              "Baseline orders": s.before,
              "Projected orders": s.after,
              "Additional orders": s.delta,
              "Baseline GOV": money(s.baseline),
              "Projected GOV": money(s.projected),
              "Incremental GOV": money(s.increase),
              "GOV change": s.change === null ? "No baseline" : pct(s.change),
              "Promotional expense": money(s.promo),
              "GOV difference less promo": money(s.increase - s.promo),
            }).map(([k, v]) => (
              <div key={k}>
                {k}
                <b>{v}</b>
              </div>
            ))}
          </div>
          <p>
            Orders = sessions × conversion, rounded to whole orders. Gross order
            value (GOV) = orders × average order value. Change compares
            projected GOV with baseline. Promotional expense is shown
            separately. GOV measures basket value. Swiggy revenue, restaurant
            revenue and profit require settlement and cost data unavailable
            here.
          </p>
        </>
      ) : (
        <p>
          Use non-negative amounts up to 1,000,000, whole sessions and
          percentages up to 100.
        </p>
      )}
    </section>
  );
}
