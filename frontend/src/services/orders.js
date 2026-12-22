import { match } from "../combos/matcher";
import { calculateBillSplit } from "../utils/billSplit";
import { MOCK_COUPONS } from "../data/mockData";
export function create(fields) {
  if (!Number.isInteger(fields.max) || fields.max < 1 || fields.max > 10)
    throw Error("Choose 1 to 10 members");
  return {
    ...fields,
    code: crypto.randomUUID().slice(0, 8).toUpperCase(),
    members: [{ id: 1, name: fields.host, isHost: true }],
    active: 1,
    items: [],
    ready: [],
    splitMode: "item_wise",
  };
}
export function join(g, name) {
  if (!g || g.closed) throw Error("Invalid or closed invitation");
  if (g.members.some((m) => m.name.toLowerCase() === name.toLowerCase()))
    throw Error("Name already taken");
  if (g.members.length >= g.max) throw Error("Group full");
  const id = g.members.length + 1;
  return { ...g, members: [...g.members, { name, id }], active: id };
}
export function bill(g) {
  if (g.bill) return g.bill;
  if (g.receipt) return g.receipt;
  if (g.combo) {
    const offer = match({ ...g, closed: false, combo: null }, g.combo);
    if (offer) return offer.after;
  }
  const sum = g.items.reduce((a, i) => a + i.pricePaise * i.quantity, 0);
  const c = MOCK_COUPONS.find(
    (x) => x.code === g.coupon && sum >= x.minOrderPaise,
  );
  return calculateBillSplit({
    ...g,
    discountPaise: c
      ? (c.discountPaise ??
        Math.min(c.maxDiscountPaise, Math.round((sum * c.percent) / 100)))
      : 0,
  });
}
export function change(g, rid, item, delta) {
  if (g.closed || g.rid !== rid) throw Error("Choose the group restaurant");
  const own = (i) => i.id === item.id && i.memberId === g.active;
  const quantity = (g.items.find(own)?.quantity || 0) + delta;
  if (quantity > 50) throw Error("Maximum 50 per dish");
  const items = g.items.filter((i) => !own(i));
  if (quantity > 0) items.push({ ...item, memberId: g.active, quantity });
  const next = { ...g, items, ready: [] };
  if (!bill(next).discountPaise) next.coupon = "";
  return next;
}
