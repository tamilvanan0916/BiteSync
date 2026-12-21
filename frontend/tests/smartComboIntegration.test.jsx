import { describe, test, expect, vi, beforeEach } from "vitest";

const hoisted = vi.hoisted(() => ({
  partnerRequest: vi.fn(),
  serverRequest: vi.fn(),
}));

vi.mock("axios", () => ({
  default: {
    create: () => ({
      request: hoisted.partnerRequest,
      get: vi.fn(),
      post: vi.fn(),
      interceptors: { request: { use: vi.fn() } },
    }),
  },
}));

vi.mock("../src/services/backend", () => ({
  request: hoisted.serverRequest,
}));

import {
  smartComboApi,
  fromBackendCombo,
  fromBackendComboSavings,
  fromBackendSuggestions,
  normalizeSmartComboError,
  toApiMealPeriod,
} from "../src/combos/apiAdapter";

beforeEach(() => {
  hoisted.partnerRequest.mockReset();
  hoisted.serverRequest.mockReset();
});

describe("Stage 8B v0.7.0 Smart Combo adapter", () => {
  test("maps backend ComboDTO fields accurately and preserves both item IDs", () => {
    const mapped = fromBackendCombo({
      id: "cmb_1",
      campus_id: "campus_main_01",
      restaurant_id: "rest_sim_01",
      name: "Biryani Duo",
      status: "ACTIVE",
      recommended_group_size: 2,
      meal_period: "snacks",
      original_price_paise: 35800,
      combo_price_paise: 31000,
      savings_paise: 4800,
      data_source: "SMART_COMBO_SIMULATION",
      items: [
        {
          id: "cbi_1",
          menu_item_id: "item_sim_0101",
          swiggy_item_id: "sim_item_0101",
          name: "Veg Dum Biryani",
          quantity: 1,
          unit_price_snapshot_paise: 18900,
        },
      ],
    });
    expect(mapped.status).toBe("Active");
    expect(mapped.meal).toBe("Evening snacks");
    expect(mapped.size).toBe(2);
    expect(mapped.originalPaise).toBe(35800);
    expect(mapped.price).toBe(31000);
    expect(mapped.savingPaise).toBe(4800);
    expect(mapped.parts[0]).toMatchObject({
      id: "sim_item_0101",
      menuItemId: "item_sim_0101",
      swiggyItemId: "sim_item_0101",
      quantity: 1,
      portion: "standard",
      variant: "standard",
    });
    expect(toApiMealPeriod("Evening snacks")).toBe("snacks");
  });

  test("never sends unsupported optimistic concurrency fields or mixes demo token on partner requests", async () => {
    hoisted.partnerRequest.mockResolvedValue({ data: { id: "cmb_1", status: "ACTIVE", items: [] } });
    await smartComboApi.updateComboPrice("cmb_1", 29900, "test-partner-key-16+");
    const priceCall = hoisted.partnerRequest.mock.calls[0][0];
    expect(priceCall.url).toBe("/api/combos/cmb_1/price");
    expect(priceCall.method).toBe("PATCH");
    expect(priceCall.headers).toEqual({ "X-Partner-Key": "test-partner-key-16+" });
    expect(priceCall.data).toEqual({ combo_price_paise: 29900 });
    for (const forbidden of [
      "version",
      "expected_version",
      "expected_cart_version",
      "quote_id",
      "idempotency_key",
    ]) {
      expect(priceCall.data).not.toHaveProperty(forbidden);
    }

    hoisted.serverRequest.mockResolvedValue({
      group_id: "grp_1",
      combo_applied: true,
      final_group_total_paise: 22000,
    });
    await smartComboApi.applyComboToGroup("grp_1", "cmb_1", "mem-tok");
    const applyCall = hoisted.serverRequest.mock.calls[0];
    expect(applyCall[0]).toBe("groups/grp_1/apply-combo");
    expect(applyCall[1]).toEqual({ combo_id: "cmb_1" });
    expect(applyCall[2]).toBe("mem-tok");
  });

  test("passes through exact backend integer-paise post-combo savings without recalculation", () => {
    const mapped = fromBackendComboSavings({
      group_id: "grp_1",
      group_status: "CLOSED",
      combo_applied: true,
      snapshot: true,
      snapshot_id: "gcs_1",
      applied_discount_paise: 5670,
      food_subtotal_before_discount_paise: 47700,
      food_subtotal_after_discount_paise: 42030,
      shared_charge_paise: 3000,
      final_group_total_paise: 45030,
      members: [],
    });
    expect(mapped.finalGroupTotalPaise).toBe(45030);
    expect(mapped.appliedDiscountPaise).toBe(5670);
    expect(mapped.snapshot).toBe(true);
    expect(fromBackendComboSavings({ group_id: "g", combo_applied: false }).comboApplied).toBe(false);
  });

  test("maps suggestions and normalizes 401/409/429/503 errors cleanly", () => {
    const sug = fromBackendSuggestions({
      group_id: "grp_1",
      suggestions: [
        {
          combo: { id: "c1", status: "ACTIVE", items: [] },
          match_status: "EXACT",
          can_apply: true,
          estimated_discount_paise: 5000,
        },
      ],
    });
    expect(sug.suggestions[0].matchStatus).toBe("EXACT");
    expect(sug.suggestions[0].combo.status).toBe("Active");

    expect(
      normalizeSmartComboError({
        response: {
          status: 503,
          data: { error: { code: "PARTNER_AUTH_NOT_CONFIGURED", message: "missing" } },
        },
      }).message,
    ).toMatch(/BITESYNC_PARTNER_API_KEY/);

    expect(
      normalizeSmartComboError({
        response: {
          status: 409,
          data: { error: { code: "COMBO_ALREADY_APPLIED", message: "dup" } },
        },
      }).message,
    ).toMatch(/Undo/);

    expect(
      normalizeSmartComboError({
        response: {
          status: 429,
          headers: { "retry-after": "15" },
          data: { error: { code: "RATE_LIMITED", message: "slow down" } },
        },
      }).message,
    ).toMatch(/15s/);
  });

  test("manual combo creation maps menu_item_id instead of swiggy_item_id", async () => {
    hoisted.partnerRequest.mockResolvedValue({ data: { id: "cmb_m", status: "PENDING_REVIEW", items: [] } });
    await smartComboApi.createManualCombo(
      {
        restaurantId: "rest_sim_01",
        name: "Manual Duo",
        items: [{ menuItemId: "item_sim_0104", quantity: 1 }],
        comboPricePaise: 12000,
        mealPeriod: "Evening snacks",
      },
      "test-partner-key-16+",
    );
    const call = hoisted.partnerRequest.mock.calls[0][0];
    expect(call.data.items).toEqual([{ menu_item_id: "item_sim_0104", quantity: 1 }]);
    expect(call.data.meal_period).toBe("snacks");
  });
});
