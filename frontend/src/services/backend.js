import { API_BASE_URL, normalizeApiError } from "./api";
import axios from "axios";
const http = axios.create({ baseURL: API_BASE_URL, timeout: 10000 });
let demo;
export async function healthy() {
  const { data } = await http.get("/api/health", { timeout: 3500 });
  return data.status === "ok" && data.db_ready;
}
const sessionKey = "bitesync.member.v1";
export function remember({
  group_id,
  member_token,
  member_id,
  display_name,
  point,
}) {
  sessionStorage.setItem(
    sessionKey,
    JSON.stringify({ group_id, member_token, member_id, display_name, point }),
  );
}
export function forget() {
  sessionStorage.removeItem(sessionKey);
}
export function restore() {
  try {
    return JSON.parse(sessionStorage.getItem(sessionKey));
  } catch {
    forget();
    return null;
  }
}

export async function request(
  path,
  data,
  member,
  method = data ? "POST" : "GET",
  retry = true,
  signal,
) {
  try {
    const headers = {};
    if (member) headers["X-Member-Token"] = member;
    else if (method === "GET") {
      demo ||= (await http.post("/api/demo-session")).data.demo_token;
      headers["X-Demo-Token"] = demo;
    }
    return (
      await http.request({ signal, url: "/api/" + path, headers, data, method })
    ).data;
  } catch (e) {
    if (e.response?.status === 401) {
      if (member)
        throw Object.assign(
          Error(
            "Session expired. Join again with an active code and an unused name, or start a new group.",
          ),
          { expired: true },
        );
      demo = null;
      if (retry && method === "GET")
        return request(path, data, member, method, false, signal);
      throw Error("Catalog session expired. Retry the catalog.");
    }
    throw Object.assign(Error(normalizeApiError(e).message), {
      code: normalizeApiError(e).code,
      status: normalizeApiError(e).status,
      offline: !e.response,
    });
  }
}
export async function catalog() {
  const campuses = (await request("campuses")).campuses.filter(
    (c) => c.is_active,
  );
  return { campuses, rows: await searchRestaurants() };
}
export async function searchRestaurants(q = "", campus, signal) {
  let offset = 0,
    rows = [];
  do {
    const params = new URLSearchParams({
      limit: "50",
      offset: String(offset),
      q,
    });
    if (campus) params.set("campus_id", campus);
    const page = await request(
      "restaurants/search?" + params,
      undefined,
      undefined,
      "GET",
      true,
      signal,
    );
    rows.push(...page.restaurants);
    offset = page.next_offset;
  } while (offset != null);
  return rows.map((r) => ({
    ...r,
    cuisines: (r.cuisine_summary || "")
      .split(",")
      .map((c) => c.trim())
      .filter(Boolean),
    deliveryTimeMins: r.eta_minutes,
    isAvailable: ["OPEN", "AVAILABLE"].includes(
      r.availability_status?.toUpperCase(),
    ),
  }));
}
export async function menu(id) {
  let page = 1,
    items = [],
    result;
  do {
    result = await request(
      "restaurants/" + id + "/menu?page_size=50&page=" + page++,
    );
    items.push(...result.items);
  } while (result.has_more);
  return items.map((i) => ({
    ...i,
    menuItemId: i.id,
    id: i.swiggy_item_id,
    pricePaise: i.price_paise,
    isVeg: i.is_veg,
  }));
}
export async function refresh(session, signal) {
  const path = "groups/" + session.group_id;
  const read = (s) =>
    request(path + s, undefined, session.member_token, "GET", false, signal);
  const g = await read(""),
    b = await read("/split");
  // Separate reads may straddle another member's mutation. Never render mismatched totals.
  if (
    g.status !== b.group_status ||
    g.items.reduce((sum, i) => sum + i.line_total_paise, 0) !==
      b.food_subtotal_paise ||
    b.members.some(
      (m) =>
        g.items
          .filter((i) => i.owner_member_id === m.member_id)
          .reduce((sum, i) => sum + i.line_total_paise, 0) !==
        m.food_subtotal_paise,
    ) ||
    g.members.length !== b.members.length
  )
    throw Error(
      "Cart changed during refresh. Refresh again for the latest bill.",
    );
  // Fetch authoritative post-combo totals without breaking pre-combo /split invariants.
  let comboSavings = null;
  let comboSavingsError = null;
  if (g.status !== "CANCELLED") {
    try {
      comboSavings = await read("/combo-savings");
    } catch (e) {
      if (e.expired) throw e;
      comboSavingsError = e.message || "Could not load combo savings.";
    }
  }
  return {
    ...session,
    status: g.status,
    name: g.title || g.restaurant.name,
    code: g.join_code,
    rid: g.restaurant.id,
    campus: g.campus_id,
    closed: g.status !== "OPEN",
    active: session.member_id,
    members: g.members.map((m) => ({
      id: m.id,
      name: m.display_name,
      isHost: m.is_owner,
    })),
    items: g.items.map((i) => ({
      line: i.id,
      lineTotal: i.line_total_paise,
      id: i.swiggy_item_id,
      name: i.name_snapshot,
      pricePaise: i.unit_price_paise,
      quantity: i.quantity,
      memberId: i.owner_member_id,
    })),
    bill: {
      foodSubtotalPaise: b.food_subtotal_paise,
      sharedDeliveryPaise: b.shared_charge_paise,
      finalGroupTotalPaise: b.group_total_paise,
      savings: { estimatedTotalSavingsPaise: b.total_estimated_savings_paise },
      memberBreakdowns: b.members.map((m) => ({
        memberId: m.member_id,
        memberName: m.display_name,
        counted: m.counted,
        foodSubtotalPaise: m.food_subtotal_paise,
        payablePaise: m.payable_paise,
        deliverySharePaise: m.allocated_shared_charge_paise,
      })),
    },
    comboSavings,
    comboSavingsError,
  };
}
