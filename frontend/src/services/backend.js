import { API_BASE_URL, normalizeApiError } from "./api";
import axios from "axios";
const http = axios.create({ baseURL: API_BASE_URL, timeout: 10000 });
let demo;
export async function request(
  path,
  data,
  member,
  method = data ? "POST" : "GET",
) {
  try {
    const headers = {};
    if (member) headers["X-Member-Token"] = member;
    else if (method === "GET") {
      demo ||= (await http.post("/api/demo-session")).data.demo_token;
      headers["X-Demo-Token"] = demo;
    }
    return (await http.request({ url: "/api/" + path, headers, data, method }))
      .data;
  } catch (e) {
    if (e.response?.status === 401) {
      demo = null;
      throw Error("Session expired. Reload and rejoin your group.");
    }
    throw Error(normalizeApiError(e).message);
  }
}
export async function catalog() {
  const campuses = (await request("campuses")).campuses.filter(
    (c) => c.is_active,
  );
  let offset = 0,
    rows = [];
  do {
    const page = await request("restaurants/search?limit=50&offset=" + offset);
    rows.push(...page.restaurants);
    offset = page.next_offset;
  } while (offset != null);
  return {
    campuses,
    rows: rows.map((r) => ({
      ...r,
      cuisines: (r.cuisine_summary || "").split(", "),
      deliveryTimeMins: r.eta_minutes,
      isAvailable: ["OPEN", "AVAILABLE"].includes(
        r.availability_status?.toUpperCase(),
      ),
    })),
  };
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
    id: i.swiggy_item_id,
    pricePaise: i.price_paise,
    isVeg: i.is_veg,
  }));
}
export async function refresh(session) {
  const path = "groups/" + session.group_id;
  const read = (s) => request(path + s, undefined, session.member_token);
  const g = await read(""),
    b = await read("/split");
  return {
    ...session,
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
  };
}
