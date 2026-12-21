import {
  act,
  render,
  screen,
  fireEvent,
  cleanup,
} from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { vi } from "vitest";
import App, { filter } from "../src/App";
import { create, join, bill, change } from "../src/services/orders";
import { MOCK_RESTAURANTS as rows } from "../src/data/mockData";
import { allocateLargestRemainder } from "../src/utils/billSplit";
const first = rows[0],
  [chicken, paneer] = first.menu;
function group() {
  return create({ name: "Lunch", host: "A", rid: first.id, max: 10 });
}
afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.restoreAllMocks();
});
test("search, category and veg", () => {
  expect(filter(rows, "avadi", "", {}, "rating")).toEqual([first]);
  expect(filter(rows, "", "Pizza", {}, "rating")[0].name).toMatch(/Crust/);
  expect(
    filter(rows, "", "", { Veg: true }, "rating").every((x) => x.isVegOnly),
  ).toBe(true);
});
test("invite validation and cap", () => {
  expect(() => join(undefined, "A")).toThrow(/Invalid/);
  expect(() => create({ max: 11 })).toThrow();
  let g = group();
  expect(() => join(g, "a")).toThrow(/taken/);
  expect(() => join({ ...g, closed: true }, "B")).toThrow();
  for (let i = 1; i < 10; i++) g = join(g, String(i));
  expect(() => join(g, "Extra")).toThrow(/full/);
});
test("cart editing, exclusion, switching and conservation", () => {
  let g = group();
  expect(bill(g).finalGroupTotalPaise).toBe(0);
  expect(() => change(g, "other", paneer, 1)).toThrow();
  g = change(g, g.rid, paneer, 2);
  expect(bill(g).foodSubtotalPaise).toBe(29800);
  expect(change(g, g.rid, paneer, -2).items).toHaveLength(0);
  g = join(change(g, g.rid, paneer, -1), "B");
  g = join(change(g, g.rid, chicken, 1), "C");
  g.coupon = "GROUP40";
  const b = bill(g);
  expect(b.finalGroupTotalPaise).toBe(31300);
  expect(b.memberBreakdowns.map((m) => m.payablePaise)).toEqual([
    14555, 16745, 0,
  ]);
  expect(b.savings.estimatedTotalSavingsPaise).toBe(7000);
  expect(
    bill({ ...g, splitMode: "equal" }).memberBreakdowns.map(
      (m) => m.payablePaise,
    ),
  ).toEqual([15650, 15650, 0]);
  expect(allocateLargestRemainder(100, [1, 1, 1])).toEqual([34, 33, 33]);
});
test("create, join, order review and simulated tracking", async () => {
  vi.spyOn(window, "confirm").mockReturnValue(true);
  render(
    <MemoryRouter initialEntries={["/create"]}>
      <App />
    </MemoryRouter>,
  );
  const type = (label, value) =>
    fireEvent.change(screen.getByLabelText(label), { target: { value } });
  const click = async (t) => {
    const el = await screen.findByText(t);
    await act(async () => {
      fireEvent.click(el);
    });
  };
  type("Group name", "Lunch");
  type("Host name", "A");
  await click("Create cart");
  await click("Join Group");
  type(
    "Invitation code",
    Object.keys(JSON.parse(localStorage.getItem("bs-campus-v2")).groups)[0],
  );
  type("Student display name", "B");
  await click("Join");
  await click("Add items");
  fireEvent.click((await screen.findAllByText("Add +"))[0]);
  await click(/Cart · ₹/);
  await click("Mark ready");
  type(/Ordering as/, "1");
  await click("Review order");
  await click("Confirm simulated order");
  for (let i = 0; i < 4; i++) await click("Advance status");
  expect(screen.getByText("Delivered")).toHaveClass("done");
});
