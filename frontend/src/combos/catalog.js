import { CAMPUSES, MOCK_RESTAURANTS } from "../data/mockData";
export const shops = MOCK_RESTAURANTS.filter((x) => x.isAvailable);
export const campuses = [CAMPUSES[0], CAMPUSES[2]];
export const meals = ["Breakfast", "Lunch", "Evening snacks", "Dinner"];
export const shop = (id) => shops.find((r) => r.id === id);
export const dish = (rid, id) => shop(rid)?.menu.find((i) => i.id === id);
export const sum = (xs, f) => xs.reduce((a, x) => a + f(x), 0);
export const ratio = (a, b) => (b ? a / b : 0);
export const pct = (v) => (v * 100).toFixed(1) + "%";
export const pack = (n) =>
  n === 1
    ? "Solo"
    : n === 2
      ? "Buddy"
      : n <= 4
        ? "Squad"
        : n <= 6
          ? "Hostel"
          : "Celebration";
export function quote(c) {
  const original = sum(
    c.parts,
    (p) => (dish(c.rid, p.id)?.pricePaise || 0) * p.quantity,
  );
  return {
    original,
    saving: original - c.price,
    rate: ratio(original - c.price, original),
    each: Math.round(c.price / c.size),
  };
}
export function valid(c) {
  return !!(
    c &&
    shop(c.rid)?.isAvailable &&
    c.name?.trim() &&
    Number.isSafeInteger(c.price) &&
    c.price > 0 &&
    c.price < quote(c).original &&
    c.parts.length >= 2 &&
    new Set(c.parts.map((p) => p.id)).size === c.parts.length &&
    c.parts.every((p) => {
      const i = dish(c.rid, p.id);
      return (
        i &&
        i.isAvailable !== false &&
        Number.isInteger(p.quantity) &&
        p.quantity > 0 &&
        p.portion === "standard" &&
        p.variant === "standard"
      );
    })
  );
}
export const signature = (c) =>
  [c.campus, c.rid, ...c.parts.map((p) => p.id + "x" + p.quantity).sort()].join(
    "|",
  );
export const vegetarian = (c) => c.parts.every((p) => dish(c.rid, p.id)?.isVeg);
export function transition(c, status, all) {
  const transitions = {
    Recommended: ["Pending Review", "Approved", "Rejected"],
    "Pending Review": ["Approved", "Rejected"],
    Approved: ["Active", "Rejected"],
    Active: ["Paused"],
    Paused: ["Active", "Rejected"],
    Rejected: ["Pending Review"],
  };
  if (!transitions[c.status]?.includes(status))
    throw Error("Review this offer before changing its status.");
  if (["Approved", "Active"].includes(status)) {
    if (!valid(c))
      throw Error(
        "Check the menu and enter a positive price below the subtotal.",
      );
    if (
      all.some(
        (o) =>
          o.id !== c.id &&
          ["Active", "Approved", "Paused"].includes(o.status) &&
          signature(o) === signature(c),
      )
    )
      throw Error("This exact pack already exists.");
  }
  return { ...c, status };
}
export function parts(ids, size) {
  return ids.map((id, index) => ({
    id,
    quantity: index === 0 ? Math.max(1, size - ids.length + 1) : 1,
    portion: "standard",
    variant: "standard",
  }));
}
export const recipes = [
  [0, 2, 4],
  [0, 2, 3],
  [0, 2, 3],
  [0, 2, 3],
  [0, 1, 2],
  [0, 1, 2],
];
export const titles = [
  "Dum Biryani",
  "Pizza Break",
  "Tiffin",
  "Smash Burger",
  "Wok Night",
  "Sweet Treat",
];
export const sizes = [2, 3, 2, 5, 7, 2];
export function starter(r, index, campus) {
  const size = sizes[index],
    ids = recipes[index].slice(0, 2).map((j) => r.menu[j].id);
  const c = {
    id: "seed-" + campuses.indexOf(campus) + "-" + r.id,
    campus,
    rid: r.id,
    size,
    name: titles[index] + " " + pack(size) + " Pack",
    parts: parts(ids, size),
    meal: meals[[1, 3, 0, 2, 3, 2][index]],
    status: "Active",
  };
  return { ...c, price: Math.round(quote(c).original * 0.88) };
}
export const seeds = campuses.flatMap((campus, k) =>
  shops.slice(0, k ? 2 : 6).map((r, i) => starter(r, i, campus)),
);
