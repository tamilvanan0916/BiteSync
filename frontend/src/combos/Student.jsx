import { useState } from "react";
import { Link } from "react-router-dom";
import { Sparkles, Users, ArrowRight } from "lucide-react";
import { useShop, Action } from "../App";
import { LiveDiscovery, LiveDetails, LiveComboSuggestion } from "./LiveStudent";
import { formatPaise as money } from "../utils/currency";
import { create, join, change } from "../services/orders";
import { intelligence } from "./service";
import { eligible, match, apply, undo } from "./matcher";
import {
  dish,
  shop,
  shops,
  campuses,
  meals,
  quote,
  valid,
  vegetarian,
  pct,
  pack,
} from "./catalog";

export const contents = (c) =>
  c.parts.map((p) => p.quantity + " × " + dish(c.rid, p.id).name).join(" · ");
const units = (c) =>
  c.parts.flatMap((p) =>
    Array.from({ length: p.quantity }, () => dish(c.rid, p.id)),
  );
function Price({ c }) {
  const { original, saving, rate, each } = quote(c);
  return (
    <>
      <div className="row combo-price">
        <b>
          {money(c.price)} <del>{money(original)}</del>
        </b>
        <small>
          Save {money(saving)} · {pct(rate)}
        </small>
      </div>
      <span>
        <Users size={16} />
        {c.size} diners · ~{money(each)} each
      </span>
    </>
  );
}
function useOffers() {
  const { data } = useShop();
  return intelligence
    .offers(data)
    .filter((x) => x.status === "Active" && valid(x));
}
function Add({ c, owners }) {
  const { g, update, run, nav, say } = useShop();
  const open = g && !g.closed;
  function add() {
    run(() => {
      let next = g;
      if (!open) {
        next = create({
          rid: c.rid,
          name: c.name + " group",
          campus: c.campus,
          host: "Host",
          max: 10,
          point: "Main gate",
        });
        for (let i = 2; i <= c.size; i++) next = join(next, "Diner " + i);
        next.active = 1;
      }
      if (!eligible(next, c))
        throw Error("Select a matching restaurant, campus and dietary budget.");
      const active = next.active;
      units(c).forEach((item, index) => {
        const owner =
          owners?.[index] ?? next.members[index % next.members.length].id;
        if (!next.members.some((m) => m.id === owner))
          throw Error("Please assign this dish again.");
        next = change({ ...next, active: owner }, c.rid, item, 1);
      });
      update({ ...next, active });
      say("Individual dishes added. Review the offer before applying.");
      nav("/cart");
    });
  }
  if (open && g.combo)
    return (
      <Action light to="/cart">
        Review applied combo
      </Action>
    );
  if (open && g.rid === c.rid && !eligible(g, c))
    return <small>Outside your current cart preferences</small>;
  if (open && !eligible(g, c))
    return (
      <Action light to={"/create?r=" + c.rid}>
        Create another group
      </Action>
    );
  return <button onClick={add}>Add to Group Cart</button>;
}
export function Select({ label, value, onChange, options }) {
  return (
    <label>
      {label}
      <select value={value || ""} onChange={(e) => onChange(e.target.value)}>
        <option value="">All</option>
        {options.map((v) => {
          const [key, name] = Array.isArray(v) ? v : [v, v];
          return (
            <option key={key} value={key}>
              {name}
            </option>
          );
        })}
      </select>
    </label>
  );
}
export function Discovery() {
  const { mock } = useShop();
  return mock ? <MockDiscovery /> : <LiveDiscovery />;
}
function MockDiscovery() {
  const { data, g, campus, save } = useShop();
  const open = g && !g.closed;
  const [f, set] = useState({});
  const filter = (name, options) => (
    <Select
      label={name}
      value={f[name]}
      options={options}
      onChange={(v) => set({ ...f, [name]: v })}
    />
  );
  const offers = useOffers(),
    history = intelligence.history(data);
  const count = (c) => history.filter((x) => x.comboId === c.id).length;
  const score = (c) =>
    f.Sort === "Price"
      ? -c.price
      : f.Sort === "Popularity"
        ? count(c)
        : quote(c).saving;
  const list = offers
    .filter(
      (c) =>
        c.campus === campus &&
        (!f.Restaurant || c.rid === f.Restaurant) &&
        (!f.Cuisine || shop(c.rid).cuisines.includes(f.Cuisine)) &&
        (!f.Diet || vegetarian(c) === (f.Diet === "Vegetarian")) &&
        (!f.Diners || pack(c.size) === f.Diners) &&
        (!f.Meal || c.meal === f.Meal) &&
        (!f.budget || quote(c).each <= Number(f.budget) * 100) &&
        [c.name, contents(c), shop(c.rid).name]
          .join(" ")
          .toLowerCase()
          .includes((f.q || "").trim().toLowerCase()),
    )
    .sort((a, b) => score(b) - score(a));
  return (
    <div className="combo-area">
      <div className="combo-title">
        <div>
          <strong>
            <Sparkles size={18} /> CAMPUS PICKS
          </strong>
          <h1>Smart Combos</h1>
          <p>Find combinations that fit your group's appetite and budget.</p>
        </div>
        {!open ? (
          <label>
            Demo campus
            <select
              value={campus}
              onChange={(e) => save({ ...data, campus: e.target.value })}
            >
              {[...new Set([campus, ...campuses])].map((x) => (
                <option key={x}>{x}</option>
              ))}
            </select>
          </label>
        ) : (
          <Action to="/cart">
            {g.name} · {g.members.length} diners <ArrowRight size={16} />
          </Action>
        )}
      </div>
      <p>
        Local simulation ·{" "}
        {open
          ? "Dishes are shared across your group by default."
          : "Adding a pack creates a local group with one demo member per serving."}{" "}
        You confirm the discount in the cart.
      </p>
      <section className="filters">
        <label>
          Search combos
          <input
            type="search"
            placeholder="Try dosa or pizza"
            value={f.q || ""}
            onChange={(e) => set({ ...f, q: e.target.value })}
          />
        </label>
        {filter("Diet", ["Vegetarian", "Non-vegetarian"])}
        {filter("Cuisine", [...new Set(shops.flatMap((r) => r.cuisines))])}
        {filter(
          "Restaurant",
          shops.map((r) => [r.id, r.name]),
        )}
        <label>
          Max ₹ per diner
          <input
            type="number"
            min="0"
            value={f.budget || ""}
            onChange={(e) => set({ ...f, budget: e.target.value })}
          />
        </label>
        {filter("Diners", [
          ["Solo", "1 · Solo"],
          ["Buddy", "2 · Buddy"],
          ["Squad", "3–4 · Squad"],
          ["Hostel", "5–6 · Hostel"],
          ["Celebration", "7–10 · Celebration"],
        ])}
        {filter("Meal", meals)}
        <label>
          Sort
          <select
            value={f.Sort || "Savings"}
            onChange={(e) => set({ ...f, Sort: e.target.value })}
          >
            {["Savings", "Popularity", "Price"].map((x) => (
              <option key={x}>{x}</option>
            ))}
          </select>
        </label>
        <button className="light" onClick={() => set({})}>
          Clear filters
        </button>
      </section>
      {!list.length && (
        <section>
          No active packs match. Try clearing filters or reviewing partner
          recommendations.
        </section>
      )}
      <div className="grid">
        {list.map((c) => (
          <article className="card" key={c.id}>
            <img alt={c.name} src={"/" + c.parts[0].id + ".jpg"} />
            <div>
              <small className="online">
                Available · {vegetarian(c) ? "Vegetarian" : "Non-vegetarian"} ·{" "}
                {c.meal}
              </small>
              <h2>{c.name}</h2>
              <b>{shop(c.rid).name}</b>
              <p>{contents(c)}</p>
              <Price c={c} />
              <p>
                {count(c)} simulated purchases{" "}
                {open &&
                  eligible(g, c) &&
                  pack(g.members.length) === pack(c.size) &&
                  " · Fits your group"}
              </p>
              <div className="wrap">
                <Action light to={"/combo-details/" + c.id}>
                  View Details
                </Action>
                <Add c={c} />
              </div>
            </div>
          </article>
        ))}
      </div>
    </div>
  );
}
export function Details({ id }) {
  const { mock } = useShop();
  return mock ? <MockDetails id={id} /> : <LiveDetails id={id} />;
}
function MockDetails({ id }) {
  const c = useOffers().find((x) => x.id === id);
  const { g } = useShop();
  const [owners, set] = useState({});
  if (!c)
    return (
      <section>
        Offer unavailable. <Link to="/smart-combos">Back to Smart Combos</Link>
      </section>
    );
  const members =
    g && !g.closed
      ? g.members
      : Array.from({ length: c.size }, (_, i) => ({
          id: i + 1,
          name: i ? "Diner " + (i + 1) : "Host",
        }));
  return (
    <div className="combo-area">
      <Link to="/smart-combos">← Back to Smart Combos</Link>
      <div className="columns">
        <section>
          <img
            className="combo-hero"
            src={"/" + c.parts[0].id + ".jpg"}
            alt={c.name}
          />
          <h1>{c.name}</h1>
          <b>
            {shop(c.rid).name} · {shop(c.rid).deliveryTimeMins} min
          </b>
          <p>
            {c.campus} · {vegetarian(c) ? "Vegetarian" : "Non-vegetarian"}
          </p>
          <Price c={c} />
          <p>{contents(c)}</p>
        </section>
        <section>
          <h2>Assign Items to Members</h2>
          <p>
            Each row is one standard portion. Change the recipient for any
            serving.
          </p>
          {units(c).map((i, n) => (
            <label className="allocation" key={n}>
              {i.name} · {money(i.pricePaise)} · {i.isVeg ? "Veg" : "Non-veg"}
              <select
                value={owners[n] ?? members[n % members.length].id}
                onChange={(e) =>
                  set({ ...owners, [n]: Number(e.target.value) })
                }
              >
                {members.map((m) => (
                  <option key={m.id} value={m.id}>
                    {m.name}
                  </option>
                ))}
              </select>
            </label>
          ))}
          <p>
            One pack per local cart. Standard portions only. No coupon stacking.
            Meal period and group size are suggestions. Estimated savings assume
            unchanged delivery and no additional taxes.
          </p>
          <Add c={c} owners={owners} />
        </section>
      </div>
    </div>
  );
}
export function ComboSuggestion({ cart }) {
  const { mock } = useShop();
  return mock ? (
    <MockComboSuggestion cart={cart} />
  ) : (
    <LiveComboSuggestion cart={cart} />
  );
}
function MockComboSuggestion({ cart }) {
  const { g, update, run, say } = useShop();
  const offers = useOffers().filter((c) => eligible(g, c));
  const [hidden, hide] = useState("");
  const matches = offers
    .map((c) => match(g, c))
    .filter(Boolean)
    .sort((a, b) => b.net - a.net);
  const best = matches[0];
  const fingerprint = JSON.stringify([g.items, best?.c.id, best?.net]);
  if (g.combo)
    return (
      <section className="suggest">
        <strong>Smart Combo applied</strong>
        <h3>
          {g.combo.name} · −{money(quote(g.combo).saving)}
        </h3>
        <p>
          Matched portions keep their original owners. No additional coupons.
          Delivery is unchanged and no additional taxes are assumed.
        </p>
        {cart && (
          <button
            className="light"
            onClick={() => {
              update(undo(g));
              say("Original prices restored");
            }}
          >
            Undo Combo
          </button>
        )}
      </section>
    );
  if (!cart) return null;
  const overlap = (c) =>
    c.parts.reduce(
      (n, p) =>
        n +
        Math.min(
          p.quantity,
          g.items
            .filter((i) => i.id === p.id)
            .reduce((a, i) => a + i.quantity, 0),
        ),
      0,
    );
  const fit = offers
    .filter((c) => pack(c.size) === pack(g.members.length))
    .sort(
      (a, b) => overlap(b) - overlap(a) || quote(b).saving - quote(a).saving,
    )[0];
  return (
    <>
      {g.comboNotice && <p className="notice">{g.comboNotice}</p>}
      {best && hidden !== fingerprint ? (
        <section className="suggest">
          <strong>
            <Sparkles size={18} /> Your cart matches a Smart Combo!
          </strong>
          <h2>
            Switch to {best.c.name} and save {money(best.net)}.
          </h2>
          <p>{contents(best.c)}</p>
          <b>
            Matched dishes {money(quote(best.c).original)} →{" "}
            {money(best.c.price)}
          </b>
          <p>
            Estimated group payable {money(best.before.finalGroupTotalPaise)} →{" "}
            {money(best.after.finalGroupTotalPaise)} · Same delivery, no
            additional taxes assumed
          </p>
          <p>
            Remaining at menu price:{" "}
            {best.left.map((i) => i.quantity + " × " + i.name).join(", ") ||
              "None"}
          </p>
          <div className="wrap">
            <button
              onClick={() =>
                run(() => {
                  update(apply(g, best.c));
                  say(
                    "Combo applied · " + money(best.net) + " estimated savings",
                  );
                })
              }
            >
              Apply Combo
            </button>
            <button className="light" onClick={() => hide(fingerprint)}>
              Keep Current Cart
            </button>
          </div>
        </section>
      ) : (
        <div className="wrap">
          <Link to="/smart-combos">Smart Combos →</Link>
          {g.coupon ? (
            "Remove the coupon to check combo pricing."
          ) : best ? (
            <button className="light" onClick={() => hide("")}>
              Show offer
            </button>
          ) : fit ? (
            <Link to={"/combo-details/" + fit.id}>
              {pack(g.members.length)} pick · {fit.name}
            </Link>
          ) : (
            <small>{pack(g.members.length)} group · No exact size match</small>
          )}
          <label>
            <input
              type="checkbox"
              checked={!!g.vegOnly}
              onChange={(e) => update({ ...g, vegOnly: e.target.checked })}
            />{" "}
            Veg offers only
          </label>
          <label>
            Max ₹ per diner{" "}
            <input
              className="small-number"
              min="0"
              type="number"
              value={g.budget ? g.budget / 100 : ""}
              onChange={(e) =>
                update({
                  ...g,
                  budget: Math.round(Number(e.target.value) * 100),
                })
              }
            />
          </label>
        </div>
      )}
    </>
  );
}
