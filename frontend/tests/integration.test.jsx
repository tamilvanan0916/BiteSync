import { vi } from "vitest";
import { act, render, screen, cleanup } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import App from "../src/App";
import * as server from "../src/services/backend";
vi.mock("../src/services/api", () => ({ IS_MOCK_MODE: false }));
vi.mock("../src/services/backend", () => ({
  healthy: async () => true,
  catalog: async () => ({
    campuses: [{ id: "campus", name: "Campus" }],
    rows: [],
  }),
  restore: () => ({ group_id: "group" }),
  forget: vi.fn(),
  refresh: vi.fn(),
}));
const group = {
  group_id: "group",
  name: "Table one",
  members: [{ id: 1, name: "Student", isHost: true }],
  active: 1,
  items: [],
  bill: {
    foodSubtotalPaise: 0,
    sharedDeliveryPaise: 0,
    finalGroupTotalPaise: 0,
    savings: { estimatedTotalSavingsPaise: 0 },
    memberBreakdowns: [],
  },
};
async function mount() {
  await act(async () => {
    render(
      <MemoryRouter initialEntries={["/cart"]}>
        <App />
      </MemoryRouter>,
    );
  });
}
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.resetAllMocks();
});
test("restore an active session and serialize polls until finalization", async () => {
  vi.useFakeTimers();
  let resolve;
  server.refresh.mockResolvedValueOnce(group).mockImplementationOnce(
    () =>
      new Promise((r) => {
        resolve = r;
      }),
  );
  await mount();
  expect(screen.getByText("Table one")).toBeVisible();
  expect(screen.queryByLabelText("Split method")).toBeNull();
  await act(async () => vi.advanceTimersByTimeAsync(15000));
  expect(server.refresh).toHaveBeenCalledTimes(2);
  await act(async () => resolve({ ...group, closed: true }));
  expect(screen.getByText("Finalized bill")).toBeVisible();
  await act(async () => vi.advanceTimersByTimeAsync(15000));
  expect(server.refresh).toHaveBeenCalledTimes(2);
});
test("expired membership is cleared with a recovery path", async () => {
  server.refresh.mockRejectedValueOnce(
    Object.assign(Error("Session expired"), { expired: true }),
  );
  await mount();
  expect(server.forget).toHaveBeenCalledOnce();
  expect(screen.getByText("Join again")).toBeVisible();
  expect(screen.getByRole("alert")).toHaveTextContent("Session expired");
});
test("unmount aborts active polling", async () => {
  vi.useFakeTimers();
  server.refresh
    .mockResolvedValueOnce(group)
    .mockImplementationOnce(() => new Promise(() => {}));
  await mount();
  await act(async () => vi.advanceTimersByTimeAsync(5000));
  const signal = server.refresh.mock.calls[1][1];
  cleanup();
  expect(signal.aborted).toBe(true);
});
