import { vi } from "vitest";
const http = vi.hoisted(() => ({
  post: vi.fn(),
  request: vi.fn(),
  interceptors: { request: { use: vi.fn() } },
}));
vi.mock("axios", () => ({ default: { create: () => http } }));
import { request } from "../src/services/backend";
test("network failure never substitutes mock data", async () => {
  http.post.mockRejectedValueOnce({ request: {} });
  await expect(request("campuses")).rejects.toThrow(/Unable to reach/);
});
test("scoped member header and expired session", async () => {
  http.request.mockRejectedValueOnce({ response: { status: 401 } });
  await expect(request("groups/g", undefined, "test")).rejects.toThrow(
    /expired/,
  );
  expect(http.request).toHaveBeenCalledWith(
    expect.objectContaining({ headers: { "X-Member-Token": "test" } }),
  );
});
test("expired catalog session renews once", async () => {
  http.post.mockResolvedValue({ data: { demo_token: "fixture" } });
  http.request
    .mockRejectedValueOnce({ response: { status: 401 } })
    .mockResolvedValueOnce({ data: { campuses: [] } });
  await expect(request("campuses")).resolves.toEqual({ campuses: [] });
});
test("reject mismatched group and split snapshots", async () => {
  const { refresh } = await import("../src/services/backend");
  http.request
    .mockResolvedValueOnce({ data: { status: "OPEN", items: [], members: [] } })
    .mockResolvedValueOnce({ data: { group_status: "CLOSED" } });
  await expect(
    refresh({ group_id: "g", member_token: "fixture" }),
  ).rejects.toThrow(/changed during refresh/);
});
