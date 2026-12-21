import { useEffect, useState } from "react";
import { NavLink, useLocation } from "react-router-dom";
import {
  LayoutDashboard,
  ChartNoAxesCombined,
  Lightbulb,
  ShoppingBasket,
  Store,
} from "lucide-react";
import { useShop } from "../App";
import { formatPaise as money } from "../utils/currency";
import { Calculator } from "./Charts";
import {
  smartComboApi,
  getPartnerKey,
  setPartnerKey,
  clearPartnerKey,
  normalizeSmartComboError,
} from "./apiAdapter";
import { pct } from "./catalog";

const pages = [
  ["dashboard", "Overview", LayoutDashboard],
  ["patterns", "Purchase Patterns", ShoppingBasket],
  ["recommendations", "Combo Recommendations", Lightbulb],
  ["active-combos", "Active Combos", Store],
  ["analytics", "Performance Analytics", ChartNoAxesCombined],
];

function LiveComboEditor({ c, partnerKey, onChanged, onError, say }) {
  const [name, setName] = useState(c.name);
  const [priceRupees, setPriceRupees] = useState(String((c.price / 100).toFixed(2)));
  const [reason, setReason] = useState("");
  const [working, setWorking] = useState(false);

  const locked = ["Active", "Rejected", "Expired"].includes(c.status);
  const parsedPaise = /^\d+(\.\d{1,2})?$/.test(priceRupees.trim())
    ? Math.round(Number(priceRupees) * 100)
    : NaN;
  const priceValid =
    Number.isSafeInteger(parsedPaise) &&
    parsedPaise > 0 &&
    parsedPaise < c.originalPaise;

  async function runAction(label, fn) {
    if (working) return;
    setWorking(true);
    onError("");
    try {
      const updated = await fn();
      say(`${updated.name} · ${label}`);
      await onChanged();
    } catch (e) {
      onError(normalizeSmartComboError(e).message);
    } finally {
      setWorking(false);
    }
  }

  return (
    <section className="editor">
      <div className="row">
        <div>
          <small>
            {c.rid} · {c.meal} · {c.status} · {c.dataSource}
          </small>
          <h3>{c.name}</h3>
        </div>
        <b>
          {money(c.price)} <del>{money(c.originalPaise)}</del> (Save{" "}
          {money(c.savingPaise)})
        </b>
      </div>
      <p>
        {(c.parts || []).map((p) => `${p.quantity} × ${p.name}`).join(" · ")}
      </p>
      {c.frequency != null && c.eligibleBaskets != null && (
        <p>
          {c.frequency}/{c.eligibleBaskets} eligible organic baskets · Support{" "}
          {pct(c.support ?? 0)} · Confidence {pct(c.confidence ?? 0)} · Lift{" "}
          {(c.lift ?? 0).toFixed(2)}×
        </p>
      )}
      {c.approvalLabel && <small>{c.approvalLabel}</small>}
      {c.explanation && <p>{c.explanation}</p>}

      {!locked && (
        <div className="filters">
          <label>
            Rename Combo
            <input
              maxLength={120}
              value={name}
              onChange={(e) => setName(e.target.value)}
            />
          </label>
          <label>
            Modify Price (₹)
            <input
              type="number"
              min="0.01"
              step="0.01"
              value={priceRupees}
              onChange={(e) => setPriceRupees(e.target.value)}
            />
          </label>
          <button
            className="light"
            disabled={working || name.trim().length < 2}
            onClick={() =>
              runAction("Renamed", () =>
                smartComboApi.updateComboName(c.id, name.trim(), partnerKey),
              )
            }
          >
            Save name
          </button>
          <button
            className="light"
            disabled={working || !priceValid}
            onClick={() =>
              runAction("Price updated", () =>
                smartComboApi.updateComboPrice(c.id, parsedPaise, partnerKey),
              )
            }
          >
            Save price
          </button>
        </div>
      )}

      <div className="wrap">
        {c.status === "Recommended" && (
          <button
            className="light"
            disabled={working}
            onClick={() =>
              runAction("Pending Review", () =>
                smartComboApi.submitComboForReview(c.id, partnerKey),
              )
            }
          >
            Submit for Review
          </button>
        )}
        {["Recommended", "Pending Review"].includes(c.status) && (
          <button
            disabled={working}
            onClick={() =>
              runAction("Approved", () =>
                smartComboApi.approveCombo(c.id, partnerKey),
              )
            }
          >
            Approve Combo
          </button>
        )}
        {["Approved", "Paused"].includes(c.status) && (
          <button
            disabled={working}
            onClick={() =>
              runAction("Activated", () =>
                smartComboApi.activateCombo(c.id, partnerKey),
              )
            }
          >
            Activate Combo
          </button>
        )}
        {["Approved", "Active"].includes(c.status) && (
          <button
            className="light"
            disabled={working}
            onClick={() =>
              runAction("Paused", () =>
                smartComboApi.pauseCombo(c.id, partnerKey),
              )
            }
          >
            Pause Combo
          </button>
        )}
        {["Recommended", "Pending Review", "Approved", "Paused"].includes(
          c.status,
        ) && (
          <>
            <input
              placeholder="Optional rejection reason"
              maxLength={300}
              value={reason}
              onChange={(e) => setReason(e.target.value)}
            />
            <button
              className="light"
              disabled={working}
              onClick={() =>
                runAction("Rejected (terminal)", () =>
                  smartComboApi.rejectCombo(c.id, reason, partnerKey),
                )
              }
            >
              Reject
            </button>
          </>
        )}
      </div>
    </section>
  );
}

export function LivePartner() {
  const { rows, say } = useShop();
  const tab = useLocation().pathname.split("/")[2] || "dashboard";
  const [keyInput, setKeyInput] = useState("");
  const [partnerKey, setActiveKey] = useState(() => getPartnerKey());
  const [period, setPeriod] = useState("30d");
  const [restaurantFilter, setRestaurantFilter] = useState("");
  const [analyzeRestId, setAnalyzeRestId] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [analytics, setAnalytics] = useState(null);
  const [patterns, setPatterns] = useState([]);
  const [recommendations, setRecommendations] = useState([]);
  const [allCombos, setAllCombos] = useState([]);
  const [lastRun, setLastRun] = useState(null);

  const selectedRest = analyzeRestId || rows[0]?.id || "";

  async function refreshAll(activeKey = partnerKey) {
    if (!activeKey) return;
    setLoading(true);
    setError("");
    try {
      const [an, pat, rec, cmb] = await Promise.all([
        smartComboApi.getAnalyticsBundle(period, activeKey),
        smartComboApi.listPatterns({
          restaurantId: restaurantFilter || undefined,
          limit: 100,
          partnerKey: activeKey,
        }),
        smartComboApi.listRecommendations({
          restaurantId: restaurantFilter || undefined,
          partnerKey: activeKey,
        }),
        smartComboApi.listPartnerCombos({
          restaurantId: restaurantFilter || undefined,
          partnerKey: activeKey,
        }),
      ]);
      setAnalytics(an);
      setPatterns(pat.patterns || []);
      setRecommendations(rec.recommendations || []);
      setAllCombos(cmb.combos || []);
    } catch (e) {
      setError(normalizeSmartComboError(e).message);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    if (partnerKey) refreshAll(partnerKey);
  }, [partnerKey, period, restaurantFilter]);

  function connectKey(e) {
    e.preventDefault();
    const cleaned = keyInput.trim();
    if (!cleaned) return;
    setPartnerKey(cleaned);
    setActiveKey(cleaned);
    setKeyInput("");
  }

  function disconnectKey() {
    clearPartnerKey();
    setActiveKey("");
    setAnalytics(null);
    setPatterns([]);
    setRecommendations([]);
    setAllCombos([]);
    setError("");
  }

  async function runAnalysis() {
    if (!selectedRest) return;
    setLoading(true);
    setError("");
    try {
      const res = await smartComboApi.analyzeRestaurant(
        selectedRest,
        {},
        partnerKey,
      );
      setLastRun(res);
      say(`Analysis ${res.status}: ${res.recommendation_count} new recommendations`);
      await refreshAll(partnerKey);
    } catch (e) {
      setError(normalizeSmartComboError(e).message);
      setLoading(false);
    }
  }

  const ov = analytics?.overview;
  const activeList = allCombos.filter((c) =>
    ["Approved", "Active", "Paused", "Rejected", "Expired"].includes(c.status),
  );

  return (
    <div className="combo-area partner">
      <aside className="partner-side">
        <strong>Partner View</strong>
        <small style={{ display: "block", color: "#cfc6be", padding: "0 12px 12px" }}>
          FastAPI v0.7.0 · Demo partner key
        </small>
        {pages.map(([slug, label, Icon]) => (
          <NavLink key={slug} to={"/partner/" + slug}>
            <Icon size={17} /> {label}
          </NavLink>
        ))}
        {partnerKey && (
          <button className="light" onClick={disconnectKey}>
            Clear Partner Key
          </button>
        )}
      </aside>

      <div className="workspace">
        <h1>
          {pages.find((p) => p[0] === tab)?.[1] || "Partner Overview"}
        </h1>

        {!partnerKey ? (
          <section>
            <h3>Connect demo partner session</h3>
            <p>
              Enter your local backend <code>BITESYNC_PARTNER_API_KEY</code>{" "}
              (kept in sessionStorage only — never hardcoded or logged).
            </p>
            <form className="wrap" onSubmit={connectKey}>
              <input
                type="password"
                aria-label="Partner API Key"
                placeholder="X-Partner-Key (16+ chars)"
                value={keyInput}
                onChange={(e) => setKeyInput(e.target.value)}
                required
              />
              <button>Connect Partner API</button>
            </form>
          </section>
        ) : (
          <>
            <section className="filters">
              <label>
                Period (Asia/Kolkata)
                <select
                  value={period}
                  onChange={(e) => setPeriod(e.target.value)}
                >
                  <option value="today">Today</option>
                  <option value="7d">7 days</option>
                  <option value="30d">30 days</option>
                </select>
              </label>
              <label>
                Filter restaurant
                <select
                  value={restaurantFilter}
                  onChange={(e) => setRestaurantFilter(e.target.value)}
                >
                  <option value="">All restaurants</option>
                  {rows.map((r) => (
                    <option key={r.id} value={r.id}>
                      {r.name}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                Analyze restaurant
                <select
                  value={selectedRest}
                  onChange={(e) => setAnalyzeRestId(e.target.value)}
                >
                  {rows.map((r) => (
                    <option key={r.id} value={r.id}>
                      {r.name}
                    </option>
                  ))}
                </select>
              </label>
              <button disabled={loading || !selectedRest} onClick={runAnalysis}>
                Run FP-Growth Analysis
              </button>
              <button
                className="light"
                disabled={loading}
                onClick={() => refreshAll(partnerKey)}
              >
                Refresh
              </button>
            </section>

            {error && (
              <section role="alert">
                <p>{error}</p>
              </section>
            )}
            {loading && <div className="skeleton">Syncing with FastAPI…</div>}
            {lastRun && (
              <p className="notice">
                Last run ({lastRun.restaurant_id}): {lastRun.status} —{" "}
                {lastRun.note}
              </p>
            )}

            {["dashboard", "analytics"].includes(tab) && ov && (
              <>
                <div className="kpis">
                  {[
                    ["Completed baskets", ov.completed_baskets],
                    ["Analysed organic", ov.analysed_baskets],
                    ["Frequent itemsets", ov.frequent_itemsets],
                    ["Association rules", ov.association_rules],
                    ["Active combos", ov.active_combos],
                    ["Recommendations", ov.recommendations],
                    ["Combo usages", ov.combo_usage_count],
                    ["Est. savings", money(ov.estimated_savings_paise)],
                    ["Avg basket", money(ov.average_basket_value_paise)],
                    ["Adoption", pct(ov.adoption_rate)],
                    ["Expired combos", ov.expired_combos],
                  ].map(([label, val]) => (
                    <div key={label}>
                      {label}
                      <b>{val}</b>
                    </div>
                  ))}
                </div>
                <p>{ov.disclaimer}</p>
                <section>
                  <h3>Restaurants breakdown</h3>
                  {(analytics?.restaurants?.restaurants || []).map((r) => (
                    <div className="row line" key={r.restaurant_id}>
                      <span>
                        <b>{r.name}</b> · {r.completed_baskets} completed ·{" "}
                        {r.active_combos} active combos
                      </span>
                      <b>{money(r.estimated_savings_paise)} saved</b>
                    </div>
                  ))}
                </section>
                <section>
                  <h3>Meal periods</h3>
                  {(analytics?.mealPeriods?.buckets || []).map((m) => (
                    <div className="row line" key={m.meal_period}>
                      <span>
                        {m.meal_period} · {m.basket_count} baskets
                      </span>
                      <b>{money(m.total_value_paise)}</b>
                    </div>
                  ))}
                  {!analytics?.mealPeriods?.buckets?.length && (
                    <p>No completed baskets in this period.</p>
                  )}
                </section>
                <section>
                  <h3>Group sizes</h3>
                  {(analytics?.groupSizes?.distribution || []).map((g) => (
                    <div className="row line" key={g.group_size}>
                      <span>Group size {g.group_size}</span>
                      <b>{g.basket_count} baskets</b>
                    </div>
                  ))}
                </section>
                <p>
                  Raw individual order history and Reset Demo Data remain
                  mock-only (partner API exposes aggregate metrics only).
                </p>
                <Calculator />
              </>
            )}

            {tab === "patterns" && (
              <>
                <p>{patterns.length} mined itemsets and association rules.</p>
                {!patterns.length && (
                  <p>
                    No patterns stored yet. Click Run FP-Growth Analysis above.
                  </p>
                )}
                {patterns.map((p) => (
                  <section key={p.id}>
                    <small>
                      {p.rid} · {p.patternType} · {p.dataSource}
                    </small>
                    <h3>{p.itemNames.join(" + ")}</h3>
                    <p>
                      {p.frequency}/{p.n} eligible baskets · Support{" "}
                      {pct(p.support)}
                      {p.confidence != null
                        ? ` · Confidence ${pct(p.confidence)}`
                        : ""}
                      {p.lift != null ? ` · Lift ${p.lift.toFixed(2)}×` : ""}
                    </p>
                  </section>
                ))}
              </>
            )}

            {tab === "recommendations" && (
              <>
                {!recommendations.length && (
                  <section>
                    No pending recommendations. Run FP-Growth Analysis to
                    generate new candidates.
                  </section>
                )}
                {recommendations.map((c) => (
                  <LiveComboEditor
                    key={c.id}
                    c={c}
                    partnerKey={partnerKey}
                    onChanged={() => refreshAll(partnerKey)}
                    onError={setError}
                    say={say}
                  />
                ))}
              </>
            )}

            {tab === "active-combos" && (
              <>
                {!activeList.length && (
                  <section>No approved, active, or paused combos yet.</section>
                )}
                {activeList.map((c) => (
                  <LiveComboEditor
                    key={c.id}
                    c={c}
                    partnerKey={partnerKey}
                    onChanged={() => refreshAll(partnerKey)}
                    onError={setError}
                    say={say}
                  />
                ))}
              </>
            )}
          </>
        )}
      </div>
    </div>
  );
}
