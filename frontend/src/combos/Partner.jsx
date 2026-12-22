import { useMemo, useState } from "react";
import { NavLink, Link, useLocation } from "react-router-dom";
import {
  LayoutDashboard,
  ChartNoAxesCombined,
  Lightbulb,
  ShoppingBasket,
  Store,
  GraduationCap,
} from "lucide-react";
import { useShop } from "../App";
import { LivePartner } from "./LivePartner";
import { intelligence } from "./service";
import { defaults, metrics } from "./analysis";
import {
  campuses,
  shops,
  shop,
  meals,
  dish,
  pack,
  quote,
  signature,
  pct,
  valid,
} from "./catalog";
import { Select, contents } from "./Student";
import { formatPaise as money } from "../utils/currency";
import { Charts, Calculator } from "./Charts";
const pages = [
  ["dashboard", "Overview", LayoutDashboard],
  ["patterns", "Purchase Patterns", ShoppingBasket],
  ["recommendations", "Combo Recommendations", Lightbulb],
  ["active-combos", "Active Combos", Store],
  ["analytics", "Performance Analytics", ChartNoAxesCombined],
];
const day = (o) => new Date(o.date).toISOString().slice(0, 10);
const matchFilters = (x, f) =>
  (!f.Campus || x.campus === f.Campus) &&
  (!f.Restaurant || x.rid === f.Restaurant) &&
  (!f.Meal || x.meal === f.Meal) &&
  (!f.Size || pack(x.size) === f.Size) &&
  (!f.Category ||
    (x.items || x.parts).some(
      (p) => dish(x.rid, p.id)?.category === f.Category,
    ));
function Facts({ c }) {
  return c.n ? (
    <p>
      {c.size === 1 ? "Individual" : "Group"} · {c.frequency} of {c.n} organic
      orders · Support {pct(c.support)} · Confidence {pct(c.confidence)} · Lift{" "}
      {c.lift.toFixed(2)}×
    </p>
  ) : (
    <p>Existing demonstration pack · excluded from organic discovery</p>
  );
}
function Editor({ c }) {
  const { data, save, say, run } = useShop();
  const [name, rename] = useState(c.name),
    [amount, price] = useState(String(c.price / 100)),
    [cost, setCost] = useState(c.cost == null ? "" : String(c.cost / 100));
  const paise = (v) =>
    /^\d+(\.\d{1,2})?$/.test(v) ? Math.round(Number(v) * 100) : NaN;
  const draft = {
    ...c,
    name: name.trim(),
    price: paise(amount),
    cost: cost === "" ? null : paise(cost),
  };
  const ok = valid(draft) && (cost === "" || Number.isSafeInteger(draft.cost));
  const q = quote(draft);
  function commit(status) {
    run(() => {
      save(intelligence.review(data, draft, status));
      say(draft.name + " · " + status);
    });
  }
  const locked = c.status === "Active";
  return (
    <div className="editor">
      <p>
        {c.n
          ? "Recurring organic purchases exceeded the selected thresholds. The most frequent party size and meal guide the pack."
          : "Historical starter offer."}{" "}
        Suggested serving size {c.size} · {c.meal}
      </p>
      <div className="filters">
        <label>
          Rename Combo
          <input
            disabled={locked}
            maxLength={55}
            value={name}
            onChange={(e) => rename(e.target.value)}
          />
        </label>
        <label>
          Modify Price (₹)
          <input
            type="number"
            min=".01"
            step=".01"
            disabled={locked}
            value={amount}
            onChange={(e) => price(e.target.value)}
          />
        </label>
        <label>
          Simulated prep cost (₹)
          <input
            type="number"
            disabled={locked}
            min="0"
            step=".01"
            value={cost}
            onChange={(e) => setCost(e.target.value)}
          />
        </label>
      </div>
      {ok ? (
        <p>
          Menu {money(q.original)} → {money(draft.price)} · Students save{" "}
          {money(q.saving)} ({pct(q.rate)}){" "}
          {cost !== "" &&
            " · Illustrative price less preparation cost " +
              money(draft.price - draft.cost) +
              " before unknown expenses. Profit unknown."}
        </p>
      ) : (
        <p className="notice">
          Supply a name, a positive price below {money(q.original)} and valid
          optional cost. Use up to two decimal places.
        </p>
      )}
      <div className="wrap">
        {!locked && (
          <button
            disabled={!ok}
            className="light"
            onClick={() =>
              commit(c.status === "Recommended" ? "Pending Review" : c.status)
            }
          >
            Save changes
          </button>
        )}
        {["Recommended", "Pending Review"].includes(c.status) && (
          <button disabled={!ok} onClick={() => commit("Approved")}>
            Approve Combo
          </button>
        )}
        {["Approved", "Paused"].includes(c.status) && (
          <button disabled={!ok} onClick={() => commit("Active")}>
            Activate Combo
          </button>
        )}
        {locked && (
          <button
            onClick={() => {
              if (
                window.confirm(
                  "Pause this offer and remove it from open demo carts?",
                )
              )
                commit("Paused");
            }}
          >
            Pause Combo
          </button>
        )}
        {!locked && c.status !== "Rejected" && (
          <button
            className="light"
            onClick={() =>
              run(() => {
                save(intelligence.review(data, c, "Rejected"));
                say("Rejected");
              })
            }
          >
            Reject Combo
          </button>
        )}
        {c.status === "Rejected" && (
          <button onClick={() => commit("Pending Review")}>
            Reopen review
          </button>
        )}
      </div>
    </div>
  );
}
function Record({ c, count }) {
  const q = quote(c);
  return (
    <section className="record">
      <div className="row">
        <strong>{shop(c.rid).name}</strong>
        <small className="badge">{c.status}</small>
      </div>
      <h3>{c.name}</h3>
      <small>
        {c.campus} · Serves {c.size} · {count} combo orders
      </small>
      <p>{contents(c)}</p>
      <Facts c={c} />
      <b>
        {money(q.original)} → {money(c.price)} · Save {money(q.saving)} (
        {pct(q.rate)})
      </b>
      <details>
        <summary>View Details</summary>
        <Editor key={c.status + c.price + c.name} c={c} />
      </details>
    </section>
  );
}
export default function Partner() {
  const { mock } = useShop();
  return mock ? <MockPartner /> : <LivePartner />;
}
function MockPartner() {
  const { data, save, say } = useShop();
  const tab = useLocation().pathname.split("/").at(-1);
  const [f, set] = useState({}),
    [t, adjust] = useState(defaults);
  const history = useMemo(() => intelligence.history(data), [data]);
  const orders = useMemo(
    () =>
      history.filter(
        (o) =>
          matchFilters(o, f) &&
          (!f.start || day(o) >= f.start) &&
          (!f.end || day(o) <= f.end),
      ),
    [history, f],
  );
  const patterns = useMemo(() => intelligence.patterns(orders, t), [orders, t]),
    all = intelligence.offers(data),
    eligible = patterns.filter((c) => c.eligible);
  const proposed = eligible
    .filter(
      (c) => !all.some((a) => a.id === c.id || signature(c) === signature(a)),
    )
    .filter(
      (c, i, list) =>
        list.findIndex((x) => signature(x) === signature(c)) === i,
    );
  const saved = all.filter((c) => matchFilters(c, f));
  const records =
    tab === "active-combos"
      ? saved.filter((c) => ["Active", "Paused"].includes(c.status))
      : [
          ...saved.filter((c) => !["Active", "Paused"].includes(c.status)),
          ...proposed,
        ];
  const m = metrics(orders);
  const controls = (label, options) => (
    <Select
      label={label}
      options={options}
      value={f[label]}
      onChange={(v) => set({ ...f, [label]: v })}
    />
  );
  const summary = {
    "Orders analysed": m.count,
    "Frequent combinations": eligible.length,
    "Recommended combos": proposed.length,
    "Pending approval": saved.filter((c) => c.status === "Pending Review")
      .length,
    "Active combos": saved.filter((c) => c.status === "Active").length,
    "Combo adoption": pct(m.adoption),
    "Completed combo orders": m.comboCount,
    "Estimated combo savings": money(m.saved),
    "Gross combo order value": money(m.gross),
    "Average food basket": money(m.average),
    "Orders / known customer": m.repeat.toFixed(2),
  };
  return (
    <div className="partner combo-area">
      <aside className="partner-side">
        <strong>
          <Store size={19} /> PARTNER DEMO
        </strong>
        {pages.map(([path, title, Icon]) => (
          <NavLink to={"/partner/" + path} key={path}>
            <Icon size={17} />
            {title}
          </NavLink>
        ))}
        <Link to="/smart-combos">
          <GraduationCap size={17} />
          Return to Student View
        </Link>
        <button
          className="light"
          onClick={() => {
            if (
              window.confirm(
                "Reset local offer changes, remove applied offers from open demo carts and reset combo analytics? Existing orders and other storage stay intact.",
              )
            ) {
              save(intelligence.reset(data));
              set({});
              adjust(defaults);
              say("Demo offers reset");
            }
          }}
        >
          Reset Demo Data
        </button>
      </aside>
      <div className="workspace" data-tab={tab}>
        <strong>Simulation using synthetic transaction data</strong>
        <h1>
          {tab === "dashboard"
            ? "Campus Combo Intelligence"
            : pages.find((p) => p[0] === tab)?.[1]}
        </h1>
        <p>
          Partner prototype · Local demonstration only. Organic patterns exclude
          packs. Completed local simulations contribute to performance.
        </p>
        <details className="segment">
          <summary>
            Filter segment · {orders.length.toLocaleString("en-IN")} completed
            baskets
          </summary>
          <div className="filters">
            {controls("Campus", campuses)}
            {controls(
              "Restaurant",
              shops.map((r) => [r.id, r.name]),
            )}
            {controls("Meal", meals)}
            {controls("Size", [
              "Solo",
              "Buddy",
              "Squad",
              "Hostel",
              "Celebration",
            ])}
            {controls("Category", [
              ...new Set(shops.flatMap((r) => r.menu.map((i) => i.category))),
            ])}
            {["start", "end"].map((key) => (
              <label key={key}>
                {key === "start" ? "From" : "Through"}
                <input
                  type="date"
                  value={f[key] || ""}
                  onChange={(e) => set({ ...f, [key]: e.target.value })}
                />
              </label>
            ))}
            <button onClick={() => set({})}>Clear filters</button>
          </div>
          <p>
            Date range applies to orders and pattern discovery. Saved offers
            retain their original review metrics.
          </p>
        </details>
        {["dashboard", "analytics"].includes(tab) && (
          <>
            <div className="kpis">
              {Object.entries(summary).map(([label, n]) => (
                <div key={label}>
                  {label}
                  <b>{n}</b>
                </div>
              ))}
            </div>
            <p>
              GOV uses food prices after discounts, excluding delivery. Repeat
              frequency uses anonymous synthetic IDs only. These simulated
              associations cannot establish revenue uplift.
            </p>
            <details>
              <summary>Completed order history · {orders.length}</summary>
              <div className="scroll">
                {orders
                  .slice()
                  .sort((a, b) => b.date - a.date)
                  .map((x) => (
                    <p key={x.id}>
                      {day(x)} · {shop(x.rid).name} · {x.meal} · {x.size} diners
                      · {x.comboId ? "Combo" : "Ordinary"} · {money(x.value)}
                    </p>
                  ))}
              </div>
            </details>
            <Charts orders={orders} patterns={patterns} />
            <Calculator />
          </>
        )}
        {["patterns", "recommendations"].includes(tab) && (
          <details>
            <summary>How rules work · Adjust thresholds</summary>
            <p>
              Each restaurant, campus and solo/group segment is separate. Each
              basket counts once per dish. Support is the share containing the
              entire set. Confidence is the share containing the final dish
              among baskets with all preceding dishes. Lift divides confidence
              by the final dish’s prevalence. Values above one indicate
              association. Group choices do not imply individual preferences.
            </p>
            <div className="filters">
              {Object.keys(t).map((k) => (
                <label key={k}>
                  Min {k}
                  {["support", "confidence"].includes(k) ? " %" : ""}
                  <input
                    type="number"
                    min="0"
                    step={k === "lift" ? 0.1 : 1}
                    value={t[k]}
                    onChange={(e) =>
                      adjust({ ...t, [k]: Math.max(0, Number(e.target.value)) })
                    }
                  />
                </label>
              ))}
            </div>
          </details>
        )}
        {tab === "patterns" && (
          <>
            <p>
              {patterns.length} pairs and triples · {eligible.length} eligible.
              Read each rule from left to right.
            </p>
            {!patterns.length && (
              <p>No organic combinations in this segment.</p>
            )}
            {patterns.map((c) => (
              <section key={c.id}>
                <strong>
                  {shop(c.rid).name} · {c.campus}
                </strong>
                <h3>
                  {c.ids
                    .slice(0, -1)
                    .map((id) => dish(c.rid, id).name)
                    .join(" + ")}{" "}
                  → {dish(c.rid, c.ids.at(-1)).name}
                </h3>
                <Facts c={c} />
                <b>
                  Serves {c.size} ·{" "}
                  {c.eligible ? "Eligible" : "Below threshold"}
                </b>
              </section>
            ))}
          </>
        )}
        {["active-combos", "recommendations"].includes(tab) && (
          <>
            {records.length === 0 && (
              <section>
                No offers in this segment. Broaden the filters or review your
                thresholds.
              </section>
            )}
            {records.map((c) => (
              <Record
                key={c.id}
                c={c}
                count={orders.filter((x) => x.comboId === c.id).length}
              />
            ))}
          </>
        )}
      </div>
    </div>
  );
}
