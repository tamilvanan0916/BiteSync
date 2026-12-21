import {
  generate,
  synthetic,
  analyze,
  metrics,
  scenario,
  defaults,
} from "../src/combos/analysis";
import {
  dish,
  seeds,
  valid,
  transition,
  quote,
  ratio,
  pack,
  vegetarian,
} from "../src/combos/catalog";
import {
  match,
  apply,
  undo,
  revalidate,
  eligible,
} from "../src/combos/matcher";
import { intelligence } from "../src/combos/service";
import { bill, change } from "../src/services/orders";
const offer = seeds[0];
const line = (id, memberId = 1, quantity = 1) => ({
  ...dish(offer.rid, id),
  memberId,
  quantity,
});
const a = "item_101",
  b = "item_103",
  d = "item_105";
const base = {
  campus: offer.campus,
  rid: offer.rid,
  code: "demo",
  active: 1,
  members: [1, 2, 3].map((id) => ({ id, name: "Diner " + id })),
  items: [line(a), line(b, 2), line(d, 3)],
};
const proposal = analyze(synthetic).find(
  (x) => x.size === 2 && x.ids.length === 3,
);
test("synthetic history is reproducible, anonymous and covers individual and group activity", () => {
  expect(generate()).toEqual(synthetic);
  expect(synthetic.length).toBe(1024);
  expect(
    synthetic.every(
      (o) =>
        new Set(o.items.map((i) => i.memberId)).size === o.size &&
        o.customer.startsWith("anon-"),
    ),
  ).toBe(true);
  expect(synthetic.some((o) => o.size === 1)).toBe(true);
});
const baskets = [[a, a, b, d], [a, b, d], [a], [d]].map((ids, id) => ({
  ...base,
  id,
  status: "completed",
  size: 2,
  items: ids.map((x) => line(x)),
}));
test("distinct presence, support, confidence, lift and triple antecedent", () => {
  const rules = analyze(baskets);
  const pair = rules.find((r) => r.ids.join() === a + "," + b);
  expect(pair).toMatchObject({
    n: 4,
    frequency: 2,
    support: 0.5,
    confidence: 2 / 3,
    lift: 4 / 3,
    eligible: false,
  });
  expect(rules.find((r) => r.ids.length === 3)).toMatchObject({
    confidence: 1,
    lift: 4 / 3,
  });
});
test("thresholds and eligible sample size", () => {
  expect(
    analyze(baskets, { ...defaults, baskets: 4, count: 2 }).some(
      (x) => x.eligible,
    ),
  ).toBe(true);
  expect(analyze(baskets).some((x) => x.eligible)).toBe(false);
  expect(proposal.eligible).toBe(true);
});
test("separate restaurant, campus and basket types; exclude combo, cancelled and duplicate orders", () => {
  const other = { ...baskets[0], rid: "rest_2", id: 9, items: seeds[1].parts };
  const data = [
    ...baskets,
    ...baskets,
    other,
    { ...baskets[0], id: 10, size: 1 },
    { ...baskets[0], id: 11, comboId: "sold" },
    { ...baskets[0], id: 12, status: "cancelled" },
    { ...baskets[0], id: 13, campus: "other" },
  ];
  expect(
    analyze(data)
      .filter((r) => r.ids.length === 3)
      .map((r) => r.n)
      .sort(),
  ).toEqual([1, 1, 4]);
  expect(analyze(data).find((x) => x.rid === "rest_2").n).toBe(1);
});
test("empty segments and zero denominators", () => {
  expect(ratio(9, 0)).toBe(0);
  expect(metrics([]).adoption).toBe(0);
  expect(analyze([])).toEqual([]);
  expect(scenario([0, 0, 4, 100, 200, 5]).change).toBeNull();
});
test.each([0, -100, 1.2, NaN, Infinity, quote(offer).original, 999999])(
  "invalid price %s",
  (price) => {
    expect(valid({ ...offer, price })).toBe(false);
    expect(() =>
      transition({ ...offer, status: "Recommended", price }, "Approved", []),
    ).toThrow();
  },
);
test("review, approve, activate, pause, reject and duplicate protection", () => {
  const approved = transition(proposal, "Approved", seeds);
  const active = transition(approved, "Active", seeds);
  expect(transition(active, "Paused", []).status).toBe("Paused");
  expect(transition(proposal, "Rejected", []).status).toBe("Rejected");
  expect(() =>
    transition({ ...proposal, id: "copy" }, "Approved", [active]),
  ).toThrow();
  expect(() => transition(proposal, "Active", [])).toThrow();
  expect(
    valid({ ...proposal, parts: [...proposal.parts, seeds[1].parts[0]] }),
  ).toBe(false);
});
test("identity, availability, portions, prices, ownership and quantities are enforced", () => {
  expect(match(base, offer).left.map((i) => i.id)).toEqual([d]);
  for (const props of [
    { id: "missing" },
    { isAvailable: false },
    { isVeg: true },
    { quantity: 0 },
    { quantity: 1.5 },
    { pricePaise: 1 },
    { variant: "large" },
    { portion: "half" },
    { memberId: 42 },
    { restaurantId: "rest_6" },
  ])
    expect(
      match({ ...base, items: [{ ...line(a), ...props }, line(b)] }, offer),
    ).toBeNull();
  expect(
    match(base, {
      ...offer,
      parts: offer.parts.map((p) => ({ ...p, quantity: 2 })),
    }),
  ).toBeNull();
  expect(match({ ...base, items: [line(a)] }, offer)).toBeNull();
});
test("partial match consumes exactly the required units, retaining leftovers and owners", () => {
  const cart = { ...base, items: [line(a, 1, 3), line(b, 2), line(d, 3)] };
  const result = match(cart, offer);
  expect(result.left).toEqual([line(a, 1, 2), line(d, 3)]);
  expect(apply(cart, offer).items).toEqual(cart.items);
});
test("block coupons, second application, unknown changes in charges and backend carts", () => {
  for (const props of [
    { coupon: "GROUP40" },
    { taxPaise: 15 },
    { sharedDeliveryPaise: 3500 },
    { group_id: "backend" },
    { bill: {} },
    { closed: true },
    { rid: "other" },
    { campus: "other" },
  ])
    expect(match({ ...base, ...props }, offer)).toBeNull();
  expect(() => apply(apply(base, offer), offer)).toThrow();
});
test("diet, budget, activation and group bands", () => {
  expect(vegetarian(offer)).toBe(false);
  expect(eligible({ ...base, vegOnly: true }, offer)).toBe(false);
  expect(eligible({ ...base, budget: 10 }, offer)).toBe(false);
  expect(eligible(base, { ...offer, status: "Paused" })).toBe(false);
  expect([2, 3, 4, 5, 6, 7, 10].map(pack)).toEqual([
    "Buddy",
    "Squad",
    "Squad",
    "Hostel",
    "Hostel",
    "Celebration",
    "Celebration",
  ]);
});
test("integer proportional allocation, deterministic rounding, no unrelated discount", () => {
  for (const splitMode of ["item_wise", "equal"]) {
    const c = { ...offer, price: quote(offer).original - 101 };
    const receipt = bill(apply({ ...base, splitMode }, c));
    expect(receipt.memberBreakdowns.map((m) => m.discountSharePaise)).toEqual([
      57, 44, 0,
    ]);
    expect(
      receipt.memberBreakdowns.reduce((s, m) => s + m.payablePaise, 0),
    ).toBe(receipt.finalGroupTotalPaise);
    expect(receipt.finalGroupTotalPaise).toBe(
      bill(base).finalGroupTotalPaise - 101,
    );
  }
});
test("undo restores prices; edits and pauses remove invalid discounts", () => {
  const g = apply(base, offer);
  expect(bill(undo(g))).toEqual(bill(base));
  expect(revalidate(change(g, g.rid, line(a), -1), [offer]).combo).toBeNull();
  const next = intelligence.review({ groups: { demo: g } }, offer, "Paused");
  expect(next.groups.demo.combo).toBeNull();
  expect(next.groups.demo.comboNotice).toMatch(/removed/);
});
test("finalized sales update metrics once; pausing and reset preserve past bills", () => {
  const group = apply(base, offer),
    receipt = bill(group);
  const order = { ...group, closed: true, date: Date.now() - 100, receipt };
  const data = { groups: { x: order, y: order } };
  const previous = metrics(synthetic),
    now = metrics(intelligence.history(data));
  expect(now.count).toBe(previous.count + 1);
  expect(now.comboCount).toBe(previous.comboCount + 1);
  expect(now.saved).toBe(previous.saved + quote(offer).saving);
  expect(now.gross).toBe(previous.gross + offer.price + line(d).pricePaise);
  const reset = intelligence.reset(data);
  expect(bill(reset.groups.x)).toEqual(receipt);
  expect(metrics(intelligence.history(reset))).toEqual(previous);
});
test("scenario distinguishes orders, gross food value and promotional expense", () => {
  expect(scenario([1000, 10, 12, 200, 250, 500])).toEqual({
    before: 100,
    after: 120,
    baseline: 2000000,
    projected: 3000000,
    increase: 1000000,
    delta: 20,
    change: 0.5,
    promo: 50000,
  });
});
