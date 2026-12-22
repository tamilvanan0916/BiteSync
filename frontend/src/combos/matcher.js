import { dish, quote, valid, vegetarian, signature } from "./catalog";
import { calculateBillSplit } from "../utils/billSplit";
export function eligible(g, c) {
  return !!(
    g &&
    !g.group_id &&
    !g.bill &&
    !g.closed &&
    c?.status === "Active" &&
    valid(c) &&
    g.rid === c.rid &&
    g.campus === c.campus &&
    (!g.vegOnly || vegetarian(c)) &&
    (!g.budget || quote(c).each <= g.budget)
  );
}
export function match(g, c) {
  if (
    !eligible(g, c) ||
    g.discountPaise ||
    g.coupon ||
    g.combo ||
    g.taxPaise ||
    g.sharedDeliveryPaise != null
  )
    return null;
  // Reserve exact units in cart order, retaining all original lines for undo.
  const remaining = new Map(c.parts.map((p) => [p.id, p.quantity]));
  const weights = g.members.map(() => 0),
    left = [];
  for (const line of g.items) {
    const i = dish(g.rid, line.id),
      index = g.members.findIndex((m) => m.id === line.memberId);
    if (
      !i ||
      index < 0 ||
      !Number.isSafeInteger(line.quantity) ||
      line.quantity < 1 ||
      i.pricePaise !== line.pricePaise ||
      i.isVeg !== line.isVeg ||
      line.isAvailable === false ||
      i.isAvailable === false ||
      (line.restaurantId && line.restaurantId !== g.rid)
    )
      return null;
    const need = remaining.get(i.id) || 0;
    const take =
      (line.variant ?? "standard") === "standard" &&
      (line.portion ?? "standard") === "standard"
        ? Math.min(need, line.quantity)
        : 0;
    if (take) {
      remaining.set(i.id, need - take);
      weights[index] += i.pricePaise * take;
    }
    if (line.quantity > take)
      left.push({ ...line, quantity: line.quantity - take });
  }
  if ([...remaining.values()].some(Boolean)) return null;
  const before = calculateBillSplit(g),
    saving = quote(c).saving;
  const after = calculateBillSplit({
    ...g,
    discountPaise: saving,
    discountWeights: weights,
  });
  const net = before.finalGroupTotalPaise - after.finalGroupTotalPaise;
  return net > 0 && after.finalGroupTotalPaise >= 0
    ? { before, after, net, left, c }
    : null;
}
export function apply(g, c) {
  if (!match(g, c)) throw Error("This combo no longer matches the cart.");
  return { ...g, combo: c, ready: [], comboNotice: "" };
}
export function undo(g, notice = "") {
  return { ...g, combo: null, ready: [], comboNotice: notice };
}
export function revalidate(g, offers) {
  if (!g?.combo || g.closed) return g;
  const c = offers.find((o) => o.id === g.combo.id);
  return c &&
    signature(c) === signature(g.combo) &&
    c.price === g.combo.price &&
    match({ ...g, combo: null }, c)
    ? g
    : undo(
        g,
        "Combo removed because its terms, availability or cart contents changed. Review the new total.",
      );
}
