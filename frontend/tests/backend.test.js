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
