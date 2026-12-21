import { useRef, useState } from "react";
import { useShop, Action, Actions, Switch, Qty } from "./App";
import { Copy, CheckCircle2 } from "lucide-react";
import { MOCK_COUPONS } from "./data/mockData";
import { ComboSuggestion } from "./combos/Student";
import { smartComboApi, normalizeSmartComboError } from "./combos/apiAdapter";
import { TRACKING_STAGES } from "./services/mockService";
import * as server from "./services/backend";
import { bill } from "./services/orders";
import { formatPaise as money } from "./utils/currency";
export { Cart, Tracking, History, Analytics };
function Cart({ page }) {
  const { mock } = useShop();
  const { g, b, r, update, run, nav, say, mutate, leave } = useShop();
  const dialog = useRef(null);
  const host = g.members.find((m) => m.isHost),
    cart = page === "cart",
    review = page === "review",
    owner = g.active === host.id;
  const ready =
    !mock ||
    b.memberBreakdowns.every((m) => !m.counted || g.ready.includes(m.memberId));
  function confirm() {
    if (
      mock &&
      !window.confirm(
        "Confirm this simulated order? No payments or deliveries.",
      )
    )
      return;
    run(async () => {
      if (mock)
        update({ ...g, date: Date.now(), receipt: b, closed: true, step: 0 });
      else await mutate("finalize", undefined, "POST");
      nav("/tracking");
    });
  }
  const blocked = owner && g.members.length > 1;
  return (
    <>
      {!mock && (
        <dialog ref={dialog} aria-labelledby="decision">
          <h2 id="decision">
            {review
              ? "Finalize this bill?"
              : owner
                ? "Cancel this group?"
                : "Leave this group?"}
          </h2>
          <p>
            {review
              ? "This locks the shared bill at the server’s latest total. No payment or order will be placed."
              : "Your items will be removed. You will lose access to this cart."}
          </p>
          <div className="wrap">
            <button className="light" onClick={() => dialog.current.close()}>
              Go back
            </button>
            <button
              onClick={() => {
                dialog.current.close();
                if (review) confirm();
                else run(leave);
              }}
            >
              {review ? "Lock bill" : "Confirm leave"}
            </button>
          </div>
        </dialog>
      )}
      <h1>{cart ? g.name : review ? "Review order" : "Split the bill"}</h1>
      <p>
        {r?.name} · {r?.deliveryTimeMins} min ·{" "}
        {g.point
          ? g.point + (!mock ? " (host note only)" : "")
          : "Collection point unavailable"}{" "}
        · Host {host.name}
      </p>
      {!mock && (
        <p className="source online">
          Open group · {g.members.length}{" "}
          {g.members.length === 1 ? "member" : "members"} · Refreshes every 5
          seconds
        </p>
      )}
      {cart && (
        <div className="wrap">
          {g.code && (
            <button
              className="light"
              onClick={() =>
                run(async () => {
                  try {
                    await navigator.clipboard.writeText(g.code);
                  } catch {
                    window.prompt("Copy your invitation code", g.code);
                    return;
                  }
                  say("Code copied");
                })
              }
            >
              <Copy size={16} /> Copy code · {g.code}
            </button>
          )}
          {mock ? (
            <Action light to="/join">
              Join Group
            </Action>
          ) : (
            <button
              onClick={() => run(async () => update(await server.refresh(g)))}
            >
              Refresh cart
            </button>
          )}
          <Action to={"/menu/" + g.rid}>Add items</Action>
          {!mock && (
            <>
              <button
                className="light"
                disabled={blocked}
                onClick={() => dialog.current.showModal()}
              >
                Leave group
              </button>
              {blocked && <small>Hosts can leave only when alone.</small>}
            </>
          )}
        </div>
      )}
      {mock && cart && (
        <p>
          Share the code in this browser only. Cart or split changes reset
          readiness.
        </p>
      )}
      <Switch />
      <ComboSuggestion cart={cart} />
      <div className="columns">
        <div>
          {b.memberBreakdowns.map((m) => {
            const liveCombo = !mock && g.comboSavings?.combo_applied ? g.comboSavings : null;
            const cm = liveCombo?.members?.find((x) => x.member_id === m.memberId);
            return (
            <section key={m.memberId}>
              <div className="row">
                <span>
                  <i>{m.memberName[0]}</i>
                  <b>{m.memberName}</b>
                </span>
                {mock &&
                  m.counted &&
                  (g.ready.includes(m.memberId) ? "✓ Ready" : "Waiting")}
              </div>
              {g.items
                .filter((i) => i.memberId === m.memberId)
                .map((i) => (
                  <div className="row line" key={i.id}>
                    <div>
                      {i.quantity} × {i.name}
                      <p>
                        {money(mock ? i.pricePaise * i.quantity : i.lineTotal)}
                      </p>
                    </div>
                    {cart && m.memberId === g.active && <Qty item={i} />}
                  </div>
                ))}
              {m.counted ? (
                <>
                  <p>
                    Food {money(m.foodSubtotalPaise)}{" "}
                    {!g.combo &&
                      !cm &&
                      g.splitMode !== "equal" &&
                      " · Delivery " +
                        money(m.deliverySharePaise) +
                        (mock
                          ? " · Discount " + money(m.discountSharePaise || 0)
                          : "")}
                  </p>
                  {mock && g.combo && (
                    <p className="online">
                      {g.splitMode === "equal" ? "Before equal split · " : ""}
                      Combo discount {money(m.discountSharePaise)} · Other
                      discounts ₹0 · Delivery {money(m.deliverySharePaise)} ·
                      Savings vs solo{" "}
                      {money(m.foodSubtotalPaise + 3000 - m.payablePaise)}
                    </p>
                  )}
                  {cm && (
                    <p className="online">
                      Combo discount −{money(cm.combo_discount_paise)} · After
                      discount {money(cm.discounted_food_subtotal_paise)} ·
                      Delivery {money(cm.allocated_shared_charge_paise)} · Est.
                      savings {money(cm.estimated_total_savings_paise)}
                    </p>
                  )}
                  <div className="row">
                    <b>
                      Owes{" "}
                      {money(cm ? cm.final_payable_paise : m.payablePaise)}
                    </b>
                    {cart && mock && g.active === m.memberId && (
                      <button
                        onClick={() =>
                          update({
                            ...g,
                            ready: g.ready.includes(g.active)
                              ? g.ready.filter((id) => id !== g.active)
                              : [...g.ready, g.active],
                          })
                        }
                      >
                        {g.ready.includes(g.active)
                          ? "Undo ready"
                          : "Mark ready"}
                      </button>
                    )}
                  </div>
                </>
              ) : (
                <p>No items · Excluded from charges</p>
              )}
            </section>
            );
          })}
        </div>
        <section>
          <h2>Group bill</h2>
          {mock && !review && (
            <>
              <select
                aria-label="Split method"
                value={g.splitMode}
                onChange={(e) =>
                  update({ ...g, splitMode: e.target.value, ready: [] })
                }
              >
                <option value="item_wise">Pay for your own items</option>
                <option value="equal">Equal split</option>
              </select>
              <select
                disabled={!!g.combo}
                aria-label="Coupon"
                value={g.coupon || ""}
                onChange={(e) =>
                  update({ ...g, coupon: e.target.value, ready: [] })
                }
              >
                <option value="">No coupon</option>
                {MOCK_COUPONS.map((c) => (
                  <option
                    key={c.code}
                    value={c.code}
                    disabled={b.foodSubtotalPaise < c.minOrderPaise}
                  >
                    {c.code} · {c.title} (min {money(c.minOrderPaise)})
                  </option>
                ))}
              </select>
            </>
          )}
          {(() => {
            const liveCombo =
              !mock && g.comboSavings?.combo_applied ? g.comboSavings : null;
            const rows = liveCombo
              ? [
                  ["Food (before combo)", liveCombo.food_subtotal_before_discount_paise],
                  ["Combo discount", -liveCombo.applied_discount_paise],
                  ["Food (after combo)", liveCombo.food_subtotal_after_discount_paise],
                  ["Delivery estimate", liveCombo.shared_charge_paise],
                  ["Total payable", liveCombo.final_group_total_paise],
                ]
              : [
                  ["Food", b.foodSubtotalPaise],
                  ["Delivery estimate", b.sharedDeliveryPaise],
                  ...(mock
                    ? [
                        [
                          g.combo ? "Combo discount" : "Discount",
                          -(b.discountPaise || 0),
                        ],
                      ]
                    : []),
                  ["Total payable", b.finalGroupTotalPaise],
                ];
            return rows.map(([label, n]) => (
              <div className="row line" key={label}>
                {label}
                <b>{money(n)}</b>
              </div>
            ));
          })()}
          <p>
            Taxes unavailable ·{" "}
            {mock
              ? "Assumes ₹30 per separate delivery and no solo discount."
              : g.comboSavings?.combo_applied
                ? "Authoritative post-combo totals from FastAPI /combo-savings. Delivery savings remain simulated/assumed."
                : "FastAPI allocates delivery by food subtotal. Equal split is mock-only."}
          </p>
          <h3>
            Estimated savings{" "}
            {money(
              !mock && g.comboSavings?.combo_applied
                ? g.comboSavings.total_estimated_savings_paise
                : b.savings.estimatedTotalSavingsPaise,
            )}
          </h3>
          {!g.items.length ? (
            <p>
              Empty cart ·{" "}
              <Action light to={"/menu/" + g.rid}>
                Choose your first dish
              </Action>
            </p>
          ) : (
            <div className="wrap">
              {cart ? (
                <Action to="/split">Split bill</Action>
              ) : (
                <Action light to="/cart">
                  Edit cart
                </Action>
              )}
              {!ready ? (
                <p>Mark every diner ready in the cart.</p>
              ) : !owner ? (
                <p>Only the host can review and confirm.</p>
              ) : review ? (
                <button
                  onClick={() =>
                    mock ? confirm() : dialog.current.showModal()
                  }
                >
                  {mock ? "Confirm simulated order" : "Finalize bill"}
                </button>
              ) : (
                <Action to="/review">Review order</Action>
              )}
            </div>
          )}
        </section>
      </div>
    </>
  );
}
function Tracking() {
  const { mock } = useShop();
  const { g, update, b, say } = useShop();
  const [mealPeriod, setMealPeriod] = useState("dinner");
  const [completion, setCompletion] = useState(null);
  const [cmpErr, setCmpErr] = useState("");
  const [cmpBusy, setCmpBusy] = useState(false);
  if (!mock) {
    const liveCombo = g.comboSavings?.combo_applied ? g.comboSavings : null;
    const host = g.members.find((m) => m.isHost);
    const isOwner = host && g.active === host.id;
    async function recordCompletion() {
      if (cmpBusy) return;
      setCmpBusy(true);
      setCmpErr("");
      try {
        const res = await smartComboApi.recordSimulatedCompletion(
          g.group_id,
          mealPeriod,
          g.member_token,
        );
        setCompletion(res);
        say(
          res.already_recorded
            ? "Simulated completion already recorded."
            : "Simulated completion recorded.",
        );
      } catch (e) {
        setCmpErr(normalizeSmartComboError(e).message);
      } finally {
        setCmpBusy(false);
      }
    }
    return (
      <section>
        <small className="source online">
          Group closed · Read only{liveCombo?.snapshot ? " · Snapshot frozen" : ""}
        </small>
        <h1>Finalized bill</h1>
        <h2>
          {g.name} ·{" "}
          {money(
            liveCombo ? liveCombo.final_group_total_paise : b.finalGroupTotalPaise,
          )}
        </h2>
        {liveCombo ? (
          <p>
            Food {money(liveCombo.food_subtotal_before_discount_paise)} − Combo{" "}
            {money(liveCombo.applied_discount_paise)} ={" "}
            {money(liveCombo.food_subtotal_after_discount_paise)} · Shared
            delivery {money(liveCombo.shared_charge_paise)} · Estimated savings{" "}
            {money(liveCombo.total_estimated_savings_paise)}
          </p>
        ) : (
          <p>
            Food {money(b.foodSubtotalPaise)} · Shared delivery{" "}
            {money(b.sharedDeliveryPaise)} · Estimated savings{" "}
            {money(b.savings.estimatedTotalSavingsPaise)}
          </p>
        )}
        {b.memberBreakdowns.map((m) => {
          const cm = liveCombo?.members?.find((x) => x.member_id === m.memberId);
          return (
            <div className="row line" key={m.memberId}>
              <div>
                <b>{m.memberName}</b>
                <p>
                  {m.counted
                    ? cm
                      ? "Food " +
                        money(cm.food_subtotal_paise) +
                        " − Combo " +
                        money(cm.combo_discount_paise) +
                        " · Delivery " +
                        money(cm.allocated_shared_charge_paise)
                      : "Food " +
                        money(m.foodSubtotalPaise) +
                        " · Delivery " +
                        money(m.deliverySharePaise)
                    : "No items"}
                </p>
              </div>
              <b>Owes {money(cm ? cm.final_payable_paise : m.payablePaise)}</b>
            </div>
          );
        })}
        {isOwner && g.status === "CLOSED" && (
          <section className="suggest">
            <strong>Record simulated completion (analytics demo)</strong>
            <p>
              Marks this closed group as a simulated completion event only — not
              a real Swiggy order or delivery.
            </p>
            <div className="wrap">
              <select
                aria-label="Meal period"
                value={mealPeriod}
                onChange={(e) => setMealPeriod(e.target.value)}
              >
                <option value="breakfast">Breakfast</option>
                <option value="lunch">Lunch</option>
                <option value="snacks">Evening snacks</option>
                <option value="dinner">Dinner</option>
                <option value="late_night">Late night</option>
              </select>
              <button disabled={cmpBusy} onClick={recordCompletion}>
                {cmpBusy ? "Recording…" : "Record simulated completion"}
              </button>
            </div>
            {cmpErr && <p role="alert">{cmpErr}</p>}
            {completion && (
              <p className="notice">
                {completion.already_recorded ? "Already recorded" : "Recorded"} ·
                Basket {completion.basket_id} · Food total (excl. delivery){" "}
                {money(completion.total_paise)} ·{" "}
                {completion.is_combo_driven ? "Combo-driven" : "Ordinary"} ·{" "}
                {completion.data_source}
              </p>
            )}
          </section>
        )}
        <p>FastAPI saved this bill. No order, payment or delivery was made.</p>
        <Actions />
      </section>
    );
  }
  return (
    <section>
      <h1>{g.name}</h1>
      <h2>
        {money(b.finalGroupTotalPaise)} ·{" "}
        {mock ? "Simulated tracking" : "Group closed"}
      </h2>
      {mock && (
        <>
          {TRACKING_STAGES.map((s, i) => (
            <p className={i <= g.step ? "done" : ""} key={s}>
              <CheckCircle2 /> {s}
            </p>
          ))}
          {g.step < 4 && (
            <button onClick={() => update({ ...g, step: g.step + 1 })}>
              Advance status
            </button>
          )}
        </>
      )}
      <Actions />
    </section>
  );
}
function History({ list }) {
  const { update, nav } = useShop();
  return list.map((x) => (
    <section key={x.code}>
      <div className="row">
        <b>
          {x.name} · {new Date(x.date).toLocaleDateString("en-IN")}
        </b>
        <button
          className="light"
          onClick={() => {
            update(x);
            nav("/tracking");
          }}
        >
          Track
        </button>
      </div>
      {bill(x)
        .memberBreakdowns.filter((m) => m.counted)
        .map((m) => (
          <p key={m.memberId}>
            {m.memberName} · {money(m.payablePaise)}
          </p>
        ))}
    </section>
  ));
}
function Analytics() {
  const { mock } = useShop();
  const { history, groups, update, nav } = useShop();
  const total = history.reduce((a, x) => a + bill(x).finalGroupTotalPaise, 0),
    months = {};
  for (const x of history) {
    const key = new Date(x.date).toLocaleDateString("en-IN", {
      month: "short",
      year: "numeric",
    });
    months[key] ??= { sum: 0, n: 0 };
    months[key].sum += bill(x).finalGroupTotalPaise;
    months[key].n++;
  }
  return (
    <>
      <h1>Savings & activity</h1>
      {mock && <p>Browser-local analytics · Simulated orders on this device</p>}
      {!mock ? (
        <p>History is unavailable in the current backend.</p>
      ) : (
        <>
          {Object.values(groups)
            .filter((x) => !x.closed)
            .map((x) => (
              <button
                key={x.code}
                className="light"
                onClick={() => {
                  update(x);
                  nav("/cart");
                }}
              >
                Resume {x.name}
              </button>
            ))}
          <h2>
            {history.length} simulated group{" "}
            {history.length === 1 ? "order" : "orders"}
          </h2>
          <div className="grid">
            {[
              [
                "Food subtotal",
                history.reduce((a, x) => a + bill(x).foodSubtotalPaise, 0),
              ],
              ["Total spent incl. delivery", total],
              [
                "Estimated savings",
                history.reduce(
                  (a, x) => a + bill(x).savings.estimatedTotalSavingsPaise,
                  0,
                ),
              ],
              ["Average order", Math.round(total / (history.length || 1))],
            ].map(([k, v]) => (
              <section key={k}>
                {k}
                <h2>{money(v)}</h2>
              </section>
            ))}
          </div>
          {history.length ? (
            <>
              <h2>Monthly spending</h2>
              {Object.entries(months).map(([k, v]) => (
                <section key={k}>
                  {k} · {v.n} {v.n === 1 ? "order" : "orders"} · {money(v.sum)}
                  <meter min="0" max={total} value={v.sum} />
                </section>
              ))}
              <h2>Order history</h2>
              <History list={history} />
            </>
          ) : (
            <p>
              Confirm a demo order to see monthly spending and individual
              contributions.
            </p>
          )}
        </>
      )}
    </>
  );
}
