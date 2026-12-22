import {
  shops,
  shop,
  dish,
  seeds,
  meals,
  recipes,
  ratio,
  sum,
  quote,
  parts,
  pack,
  titles,
  sizes,
} from "./catalog";
export const defaults = {
  baskets: 50,
  count: 10,
  support: 5,
  confidence: 50,
  lift: 1.1,
};
export function generate(seed = 2516) {
  // Fixed 32-bit linear congruential sequence; dates never depend on today.
  const random = () =>
    (seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0) / 4294967296;
  const rows = [];
  for (const offer of seeds) {
    const { rid, campus } = offer,
      r = shop(rid),
      idx = shops.indexOf(r);
    const ids = recipes[idx].map((j) => r.menu[j].id);
    for (const group of [true, false])
      for (let j = 0; j < 64; j++) {
        const combo = group && j < 8 - (idx % 4) ? offer : null;
        const size = group
          ? combo
            ? offer.size
            : j % 4
              ? sizes[idx]
              : 2 + Math.floor(random() * 9)
          : 1;
        const selected = combo
          ? combo.parts.flatMap((p) => Array(p.quantity).fill(p.id))
          : j < 34 - idx
            ? ids.slice(0, j < 27 - idx ? 3 : 2)
            : [r.menu[Math.floor(random() * r.menu.length)].id];
        while (selected.length < size) selected.push(selected[0]);
        const items = [];
        selected.forEach((id, n) => {
          const memberId = (n % size) + 1,
            old = items.find((x) => x.id === id && x.memberId === memberId);
          if (old) old.quantity++;
          else
            items.push({
              memberId,
              id,
              quantity: 1,
              pricePaise: dish(rid, id).pricePaise,
            });
        });
        const meal =
          random() < 0.65 ? offer.meal : meals[Math.floor(random() * 4)];
        const date = Date.UTC(
          2026,
          8,
          1 + Math.floor(random() * 105),
          [3, 7, 11, 14][meals.indexOf(meal)],
        );
        rows.push({
          id: "synthetic-" + rows.length,
          customer: "anon-" + Math.floor(random() * 360),
          campus,
          rid,
          date,
          meal,
          size,
          items,
          status: "completed",
          comboId: combo?.id,
          saved: combo ? quote(combo).saving : 0,
          value: combo
            ? combo.price
            : sum(items, (i) => i.pricePaise * i.quantity),
        });
      }
  }
  return rows;
}
export const synthetic = generate();
export function completed(groups) {
  return Object.values(groups)
    .filter((g) => g.closed && g.date && g.items.length)
    .map((g) => {
      const hour = new Date(g.date).getHours();
      return {
        id: "local-" + g.code,
        customer: null,
        campus: g.campus,
        rid: g.rid,
        date: g.date,
        meal: meals[hour < 11 ? 0 : hour < 16 ? 1 : hour < 19 ? 2 : 3],
        size: new Set(g.items.map((i) => i.memberId)).size,
        items: g.items.map(({ id, quantity, pricePaise, memberId }) => ({
          id,
          quantity,
          pricePaise,
          memberId,
        })),
        status: "completed",
        comboId: g.combo?.id,
        saved: g.combo ? quote(g.combo).saving : 0,
        value:
          sum(g.items, (i) => i.pricePaise * i.quantity) -
          (g.receipt?.discountPaise || 0),
      };
    });
}
export function unique(rows) {
  return [
    ...new Map(
      rows
        .filter(
          (x) =>
            x.status === "completed" &&
            x.items.length &&
            x.items.every((i) => i.quantity > 0 && dish(x.rid, i.id)),
        )
        .map((x) => [x.id, x]),
    ).values(),
  ];
}
export function analyze(rows, t = defaults) {
  const groups = new Map();
  for (const x of unique(rows)) {
    if (x.comboId) continue;
    const key = [x.campus, x.rid, x.size === 1 ? "individual" : "group"].join(
      "|",
    );
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(x);
  }
  const result = [];
  for (const [key, baskets] of groups) {
    const { campus, rid } = baskets[0],
      n = baskets.length;
    const counts = new Map();
    function count(ids, x) {
      const k = ids.join(",");
      if (!counts.has(k)) counts.set(k, { ids, orders: [] });
      counts.get(k).orders.push(x);
    }
    for (const x of baskets) {
      const ids = [...new Set(x.items.map((i) => i.id))].sort();
      ids.forEach((a, i) => {
        count([a], x);
        for (let j = i + 1; j < ids.length; j++) {
          count([a, ids[j]], x);
          for (let k = j + 1; k < ids.length; k++)
            count([a, ids[j], ids[k]], x);
        }
      });
    }
    // Stable ID order defines one direction per set: all but the last predict the last.
    for (const { ids, orders } of counts.values()) {
      if (ids.length < 2) continue;
      const frequency = orders.length,
        support = frequency / n,
        confidence =
          frequency / counts.get(ids.slice(0, -1).join(",")).orders.length,
        lift = confidence / (counts.get(ids.at(-1)).orders.length / n);
      const eligible =
        n >= t.baskets &&
        frequency >= t.count &&
        support * 100 >= t.support &&
        confidence * 100 >= t.confidence &&
        lift >= t.lift;
      const mode = (f) =>
        [...new Set(orders.map(f))].sort(
          (a, b) =>
            orders.filter((x) => f(x) === b).length -
            orders.filter((x) => f(x) === a).length,
        )[0];
      const size = mode((x) => x.size),
        meal = mode((x) => x.meal);
      const c = {
        id: encodeURIComponent(key + "-" + ids.join("-")).replaceAll("%", "_"),
        rid,
        campus,
        ids,
        frequency,
        n,
        support,
        confidence,
        lift,
        eligible,
        size,
        meal,
        parts: parts(ids, size),
        name:
          titles[shops.indexOf(shop(rid))] +
          " " +
          pack(size) +
          " " +
          (ids.length === 3 ? "Trio" : "Duo"),
        status: "Recommended",
      };
      result.push({ ...c, price: Math.round((quote(c).original * 82) / 100) });
    }
  }
  return result.sort(
    (a, b) =>
      Number(b.eligible) - Number(a.eligible) ||
      Number(a.size === 1) - Number(b.size === 1) ||
      b.ids.length - a.ids.length ||
      b.frequency - a.frequency,
  );
}
export function metrics(rows) {
  const orders = unique(rows),
    combos = orders.filter((x) => x.comboId);
  const known = orders.filter((x) => x.customer);
  return {
    count: orders.length,
    adoption: ratio(combos.length, orders.length),
    comboCount: combos.length,
    saved: sum(combos, (x) => x.saved),
    gross: sum(combos, (x) => x.value),
    average: Math.round(
      ratio(
        sum(orders, (x) => x.value),
        orders.length,
      ),
    ),
    repeat: ratio(known.length, new Set(known.map((x) => x.customer)).size),
  };
}
export function scenario([sessions, base, proposed, aov, next, expense]) {
  const before = Math.round((sessions * base) / 100),
    after = Math.round((sessions * proposed) / 100);
  const baseline = before * Math.round(aov * 100),
    projected = after * Math.round(next * 100);
  return {
    before,
    after,
    baseline,
    projected,
    increase: projected - baseline,
    delta: after - before,
    change: baseline ? (projected - baseline) / baseline : null,
    promo: Math.round(expense * 100),
  };
}
