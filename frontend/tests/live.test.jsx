import { vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
vi.mock("../src/services/api", () => ({ IS_MOCK_MODE: false }));
vi.mock("../src/services/backend", () => ({
  catalog: async () => {
    throw Error("Backend offline");
  },
}));
import App from "../src/App";
test("backend failure displays retry without showing local restaurants", async () => {
  render(
    <MemoryRouter initialEntries={["/food"]}>
      <App />
    </MemoryRouter>,
  );
  expect(await screen.findByRole("alert")).toHaveTextContent("Backend offline");
  expect(screen.queryByText(/Avadi Dum/)).toBeNull();
  expect(screen.getByText("Retry backend")).toBeVisible();
});
