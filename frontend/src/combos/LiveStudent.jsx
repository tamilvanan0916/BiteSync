import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Sparkles, Users, ArrowRight } from "lucide-react";
import { useShop, Action } from "../App";
import { formatPaise as money } from "../utils/currency";
import * as server from "../services/backend";
import { smartComboApi, normalizeSmartComboError } from "./apiAdapter";
import { pct } from "./catalog";

const formatParts = (c) =>
  (c.parts || []).map((p) => `${p.quantity} × ${p.name}`).join(" · ");

function LivePrice({ c }) {
  const rate = c.originalPaise > 0 ? c.savingPaise / c.originalPaise : 0;
  const each = c.size > 0 ? Math.round(c.price / c.size) : c.price;
  return (
    <>
      <div className="row combo-price">
        <b>
          {money(c.price)} <del>{money(c.originalPaise)}</del>
        </b>
        <small>
          Save {money(c.savingPaise)} · {pct(rate)}
        </small>
      </div>
      <span>
        <Users size={16} />
        {c.size} diners · ~{money(each)} each
      </span>
    </>
  );
}

export function LiveDiscovery() {
  const { rows } = useShop();
  const [combos, setCombos] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [swiggyStatus, setSwiggyStatus] = useState(null);
  const [filters, setFilters] = useState({});

  function loadCombos() {
    const controller = new AbortController();
    setLoading(true);
    setError("");
    Promise.all([
      smartComboApi.listActiveCombos({ signal: controller.signal }),
      smartComboApi.getSwiggyStatus(controller.signal).catch(() => null),
    ])
      .then(([res, sw]) => {
        if (controller.signal.aborted) return;
        setCombos(res.combos || []);
        setSwiggyStatus(sw);
      })
      .catch((e) => {
        if (controller.signal.aborted) return;
        setError(normalizeSmartComboError(e).message);
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }

  useEffect(() => loadCombos(), []);

  const restName = (rid) => rows.find((r) => r.id === rid)?.name || rid;
  const filtered = combos
    .filter((c) => {
      const q = (filters.q || "").trim().toLowerCase();
      return (
        (!filters.restaurant || c.rid === filters.restaurant) &&
        (!filters.meal || c.meal === filters.meal) &&
        (!filters.budget || c.price / Math.max(1, c.size) <= Number(filters.budget) * 100) &&
        (!q ||
          c.name.toLowerCase().includes(q) ||
          restName(c.rid).toLowerCase().includes(q) ||
          formatParts(c).toLowerCase().includes(q))
      );
    })
    .sort((a, b) =>
      filters.sort === "price"
        ? a.price - b.price
        : b.savingPaise - a.savingPaise,
    );

  return (
    <div className="combo">
      <div className="row">
        <div>
          <span className="pill">
            <Sparkles size={15} /> Smart Combos · FastAPI v0.7.0
          </span>
          <h1>Active campus combos</h1>
        </div>
        <small>
          {swiggyStatus
            ? `Catalog: ${swiggyStatus.active_catalog_source} · Live Swiggy MCP: ${
                swiggyStatus.backend_connected ? "connected" : "disconnected"
              } · Coupons unavailable`
            : "Simulated catalog · BiteSync demo approvals (not official Swiggy offers)"}
        </small>
      </div>

      <section className="filters">
        <label>
          Search
          <input
            placeholder="Combo, restaurant or dish"
            value={filters.q || ""}
            onChange={(e) => setFilters({ ...filters, q: e.target.value })}
          />
        </label>
        <label>
          Restaurant
          <select
            value={filters.restaurant || ""}
            onChange={(e) =>
              setFilters({ ...filters, restaurant: e.target.value })
            }
          >
            <option value="">All</option>
            {rows.map((r) => (
              <option key={r.id} value={r.id}>
                {r.name}
              </option>
            ))}
          </select>
        </label>
        <label>
          Meal
          <select
            value={filters.meal || ""}
            onChange={(e) => setFilters({ ...filters, meal: e.target.value })}
          >
            <option value="">All</option>
            {["Breakfast", "Lunch", "Evening snacks", "Dinner", "Late night", "All day"].map(
              (m) => (
                <option key={m} value={m}>
                  {m}
                </option>
              ),
            )}
          </select>
        </label>
        <label>
          Max ₹ per diner
          <input
            type="number"
            min="0"
            value={filters.budget || ""}
            onChange={(e) => setFilters({ ...filters, budget: e.target.value })}
          />
        </label>
        <label>
          Sort
          <select
            value={filters.sort || "savings"}
            onChange={(e) => setFilters({ ...filters, sort: e.target.value })}
          >
            <option value="savings">Highest saving</option>
            <option value="price">Lowest price</option>
          </select>
        </label>
      </section>

      {loading && <div className="skeleton">Loading active combos…</div>}
      {!loading && error && (
        <section role="alert">
          <p>{error}</p>
          <button onClick={loadCombos}>Retry combos</button>
        </section>
      )}
      {!loading && !error && filtered.length === 0 && (
        <section>
          <h3>No active combos right now</h3>
          <p>
            Open Partner View to run FP-Growth analysis and approve/activate a
            simulated combo.
          </p>
        </section>
      )}
      {!loading && !error && filtered.length > 0 && (
        <div className="grid">
          {filtered.map((c) => (
            <article className="card combo-card" key={c.id}>
              <div>
                <small>
                  {restName(c.rid)} · {c.meal} · {c.dataSource}
                </small>
                <h2>{c.name}</h2>
                <p>{formatParts(c)}</p>
                <LivePrice c={c} />
                <div className="row">
                  <Link className="btn light" to={"/combo-details/" + c.id}>
                    View Details <ArrowRight size={15} />
                  </Link>
                </div>
              </div>
            </article>
          ))}
        </div>
      )}
    </div>
  );
}

export function LiveDetails({ id }) {
  const { rows, g, update, run, nav, say } = useShop();
  const [combo, setCombo] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [adding, setAdding] = useState(false);

  function loadCombo() {
    const controller = new AbortController();
    setLoading(true);
    setError("");
    smartComboApi
      .getActiveCombo(id, controller.signal)
      .then((c) => {
        if (!controller.signal.aborted) setCombo(c);
      })
      .catch((e) => {
        if (!controller.signal.aborted) {
          setError(
            e.status === 404
              ? "This combo is not active or has expired."
              : normalizeSmartComboError(e).message,
          );
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }

  useEffect(() => loadCombo(), [id]);

  if (loading) return <div className="skeleton">Loading combo details…</div>;
  if (error || !combo) {
    return (
      <section role="alert">
        <h2>Combo unavailable</h2>
        <p>{error || "Combo not found."}</p>
        <div className="wrap">
          <button className="light" onClick={loadCombo}>
            Retry
          </button>
          <Link className="btn" to="/smart-combos">
            Back to Smart Combos
          </Link>
        </div>
      </section>
    );
  }

  const rest = rows.find((r) => r.id === combo.rid);
  const matchingOpenGroup = g && !g.closed && g.rid === combo.rid;

  function addItemsToGroup() {
    if (!matchingOpenGroup || adding) return;
    setAdding(true);
    run(async () => {
      try {
        for (const p of combo.parts) {
          await server.request(
            `groups/${g.group_id}/items`,
            { swiggy_item_id: p.swiggyItemId, quantity: p.quantity },
            g.member_token,
            "POST",
          );
        }
        update(await server.refresh(g));
        say("Combo dishes added to group cart. Review and apply in Cart.");
        nav("/cart");
      } finally {
        setAdding(false);
      }
    });
  }

  return (
    <div className="combo">
      <Link to="/smart-combos">← Smart Combos</Link>
      <div className="columns">
        <section>
          <small>
            {rest?.name || combo.rid} · {combo.meal} · {combo.dataSource}
          </small>
          <h1>{combo.name}</h1>
          <p>{combo.description}</p>
          {combo.explanation && <p className="notice">{combo.explanation}</p>}
          <LivePrice c={combo} />
          <h3>Included dishes</h3>
          {combo.parts.map((p) => (
            <div className="row line" key={p.swiggyItemId}>
              <span>
                {p.quantity} × {p.name}
              </span>
              <b>{money(p.unitPricePaise * p.quantity)}</b>
            </div>
          ))}
          {combo.approvalLabel && <small>{combo.approvalLabel}</small>}
        </section>
        <section>
          <h2>Add to your group cart</h2>
          <p>
            Adding dishes never auto-applies the combo. Review and explicitly
            apply in Cart. Delivery fees and savings are simulated/assumed.
          </p>
          {matchingOpenGroup ? (
            <button disabled={adding} onClick={addItemsToGroup}>
              {adding ? "Adding…" : "Add dishes to open cart"}
            </button>
          ) : (
            <Action to={"/create?r=" + combo.rid}>
              Create group for {rest?.name || "this restaurant"}
            </Action>
          )}
        </section>
      </div>
    </div>
  );
}

export function LiveComboSuggestion({ cart }) {
  const { g, update, run, say } = useShop();
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState("");
  const [hidden, setHidden] = useState("");

  function loadSuggestions() {
    if (!g?.group_id || !g?.member_token || g.closed) return;
    const controller = new AbortController();
    setLoading(true);
    setErr("");
    smartComboApi
      .getGroupComboSuggestions(g.group_id, g.member_token, controller.signal)
      .then((res) => {
        if (!controller.signal.aborted) setData(res);
      })
      .catch((e) => {
        if (!controller.signal.aborted) {
          setErr(normalizeSmartComboError(e).message);
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }

  const totalQty = (g?.items || []).reduce((n, i) => n + i.quantity, 0);
  useEffect(
    () => loadSuggestions(),
    [g?.group_id, totalQty, g?.comboSavings?.combo_applied, g?.closed],
  );

  const applied = g?.comboSavings?.combo_applied ? g.comboSavings : null;

  function handleUndo() {
    run(async () => {
      await smartComboApi.removeAppliedCombo(g.group_id, g.member_token);
      update(await server.refresh(g));
      say("Combo removed. Original menu totals restored.");
    });
  }

  function handleApply(comboId) {
    run(async () => {
      await smartComboApi.applyComboToGroup(
        g.group_id,
        comboId,
        g.member_token,
      );
      update(await server.refresh(g));
      say("Combo applied using authoritative server totals.");
    });
  }

  if (g?.comboSavingsError) {
    return (
      <section className="suggest" role="alert">
        <strong>Applied combo needs attention</strong>
        <p>{g.comboSavingsError}</p>
        {cart && (
          <button className="light" onClick={handleUndo}>
            Remove applied combo
          </button>
        )}
      </section>
    );
  }

  if (applied) {
    return (
      <section className="suggest">
        <strong>Smart Combo applied · Server verified</strong>
        <h3>
          {applied.combo_name} · −{money(applied.applied_discount_paise)}
        </h3>
        <p>
          Food {money(applied.food_subtotal_before_discount_paise)} →{" "}
          {money(applied.food_subtotal_after_discount_paise)} · Delivery{" "}
          {money(applied.shared_charge_paise)} ({applied.shared_charge_source})
          · Total {money(applied.final_group_total_paise)}
        </p>
        <small>{applied.approval_label}</small>
        {cart && !g.closed && (
          <div className="wrap">
            <button className="light" onClick={handleUndo}>
              Undo Combo
            </button>
          </div>
        )}
      </section>
    );
  }

  if (!cart || g?.closed) return null;

  const exact = (data?.suggestions || []).find(
    (s) => s.matchStatus === "EXACT" && s.canApply,
  );
  const partial = (data?.suggestions || []).find(
    (s) => s.matchStatus === "PARTIAL",
  );
  const fingerprint = exact ? `${exact.combo.id}:${exact.estimatedDiscountPaise}` : "";

  if (loading) {
    return (
      <div className="wrap">
        <small>Checking server combo suggestions…</small>
      </div>
    );
  }
  if (err) {
    return (
      <div className="wrap" role="alert">
        <small>{err}</small>
        <button className="light" onClick={loadSuggestions}>
          Retry suggestions
        </button>
      </div>
    );
  }
  if (exact && hidden !== fingerprint) {
    return (
      <section className="suggest">
        <strong>
          <Sparkles size={18} /> Your cart matches a Smart Combo!
        </strong>
        <h2>
          Apply {exact.combo.name} and save {money(exact.estimatedDiscountPaise)}.
        </h2>
        <p>{formatParts(exact.combo)}</p>
        <p>
          Matched units: {exact.matchedUnitCount}/{exact.requiredUnitCount} ·
          Unmatched cart lines kept at full price:{" "}
          {exact.unmatchedCartItemIds.length}
        </p>
        <div className="wrap">
          <button onClick={() => handleApply(exact.combo.id)}>
            Apply Combo
          </button>
          <button className="light" onClick={() => setHidden(fingerprint)}>
            Keep Current Cart
          </button>
        </div>
      </section>
    );
  }
  return (
    <div className="wrap">
      <Link to="/smart-combos">Smart Combos →</Link>
      {partial ? (
        <small>
          Partial match: {partial.combo.name} ({partial.matchedUnitCount}/
          {partial.requiredUnitCount} units)
        </small>
      ) : (
        <small>No exact combo match for this cart yet.</small>
      )}
    </div>
  );
}
