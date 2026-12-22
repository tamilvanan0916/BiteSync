import { describe, expect, test } from "vitest";
import {
  formatTime12h,
  getItemDescription,
  getOperatingStatus,
  getRestaurantMeta,
} from "../src/utils/demoCatalogMeta";

describe("Asia/Kolkata operating hours and demo catalog metadata", () => {
  test("formats 24h times into 12h labels", () => {
    expect(formatTime12h("09:00")).toBe("9:00 AM");
    expect(formatTime12h("16:00")).toBe("4:00 PM");
    expect(formatTime12h("00:00")).toBe("12:00 AM");
    expect(formatTime12h("02:00")).toBe("2:00 AM");
    expect(formatTime12h("12:30")).toBe("12:30 PM");
  });

  test("handles daytime hours in Asia/Kolkata (UTC+05:30)", () => {
    const hours = { open: "09:00", close: "22:30", timezone: "Asia/Kolkata" };
    // 10:00 IST == 04:30 UTC -> Open
    expect(getOperatingStatus(hours, new Date("2026-12-22T04:30:00Z"))).toMatchObject({
      isOpen: true,
      label: "Open Now",
      detail: "Closes at 10:30 PM",
      timezone: "IST",
    });
    // 08:30 IST == 03:00 UTC -> Closed
    expect(getOperatingStatus(hours, new Date("2026-12-22T03:00:00Z"))).toMatchObject({
      isOpen: false,
      label: "Closed",
      detail: "Opens at 9:00 AM",
    });
    // 23:00 IST == 17:30 UTC -> Closed
    expect(getOperatingStatus(hours, new Date("2026-12-22T17:30:00Z"))).toMatchObject({
      isOpen: false,
      label: "Closed",
      detail: "Opens at 9:00 AM",
    });
  });

  test("handles midnight-crossing hours (16:00 -> 02:00 IST)", () => {
    const hours = { open: "16:00", close: "02:00", timezone: "Asia/Kolkata" };
    // 17:00 IST == 11:30 UTC -> Open
    expect(getOperatingStatus(hours, new Date("2026-12-22T11:30:00Z")).isOpen).toBe(true);
    // 01:15 IST == 19:45 UTC previous day -> Open after midnight
    expect(getOperatingStatus(hours, new Date("2026-12-21T19:45:00Z")).isOpen).toBe(true);
    // 02:00 IST == 20:30 UTC previous day -> Closed at closing boundary
    expect(getOperatingStatus(hours, new Date("2026-12-21T20:30:00Z"))).toMatchObject({
      isOpen: false,
      label: "Closed",
      detail: "Opens at 4:00 PM",
    });
    // 12:00 IST == 06:30 UTC -> Closed midday
    expect(getOperatingStatus(hours, new Date("2026-12-22T06:30:00Z")).isOpen).toBe(false);
  });

  test("respects backend closed status even inside demo hours", () => {
    const meta = getRestaurantMeta(
      { id: "rest_sim_01", isAvailable: false, cuisines: ["Biryani"] },
      { id: "campus_main_01", name: "BiteSync Demo Campus", city: "Chennai" },
      new Date("2026-12-22T07:00:00Z"), // 12:30 IST
    );
    expect(meta.isOpen).toBe(false);
    expect(meta.statusLabel).toBe("Closed");
    expect(meta.locationLabel).toContain("illustrative");
    expect(meta.isIllustrativeHours).toBe(true);
  });

  test("provides meaningful demo descriptions without inventing ratings", () => {
    expect(
      getItemDescription({ id: "sim_item_0401", category: "Rolls" }),
    ).toMatch(/paneer/i);
    expect(
      getItemDescription({ id: "unknown_item", category: "Desserts" }),
    ).toMatch(/desserts/i);
  });
});
