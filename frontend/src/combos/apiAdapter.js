import axios from "axios";
import * as apiModule from "../services/api";
import * as server from "../services/backend";

const PARTNER_KEY_STORAGE = "bitesync_partner_key";

/**
 * Isolated partner axios instance — NEVER sends X-Demo-Token or X-Member-Token
 * alongside X-Partner-Key (backend strictly returns 401 if a wrong partner key
 * accompanies a valid demo token). Lazily instantiated so partial test mocks
 * of ../services/api (e.g. { IS_MOCK_MODE: false }) never fail at import time.
 */
let _partnerHttp = null;
function getPartnerHttp() {
  if (!_partnerHttp) {
    _partnerHttp = axios.create({
      baseURL: apiModule.API_BASE_URL || "http://127.0.0.1:8000",
      timeout: 15000,
      headers: {
        "Content-Type": "application/json",
      },
    });
  }
  return _partnerHttp;
}

export function getPartnerKey() {
  try {
    return sessionStorage.getItem(PARTNER_KEY_STORAGE) || "";
  } catch {
    return "";
  }
}

export function setPartnerKey(key) {
  try {
    const trimmed = String(key || "").trim();
    if (trimmed) {
      sessionStorage.setItem(PARTNER_KEY_STORAGE, trimmed);
    } else {
      sessionStorage.removeItem(PARTNER_KEY_STORAGE);
    }
  } catch {
    // Ignore storage unavailability
  }
}

export function clearPartnerKey() {
  setPartnerKey("");
}

export const MEAL_FROM_API = {
  breakfast: "Breakfast",
  lunch: "Lunch",
  snacks: "Evening snacks",
  dinner: "Dinner",
  late_night: "Late night",
  all: "All day",
};

export const MEAL_TO_API = {
  Breakfast: "breakfast",
  Lunch: "lunch",
  "Evening snacks": "snacks",
  Dinner: "dinner",
  "Late night": "late_night",
  "All day": "all",
  breakfast: "breakfast",
  lunch: "lunch",
  snacks: "snacks",
  dinner: "dinner",
  late_night: "late_night",
  all: "all",
};

export const STATUS_FROM_API = {
  RECOMMENDED: "Recommended",
  PENDING_REVIEW: "Pending Review",
  APPROVED: "Approved",
  ACTIVE: "Active",
  PAUSED: "Paused",
  REJECTED: "Rejected",
  EXPIRED: "Expired",
};

export const STATUS_TO_API = {
  Recommended: "RECOMMENDED",
  "Pending Review": "PENDING_REVIEW",
  Approved: "APPROVED",
  Active: "ACTIVE",
  Paused: "PAUSED",
  Rejected: "REJECTED",
  Expired: "EXPIRED",
};

export function toApiMealPeriod(label, fallback = "dinner") {
  return MEAL_TO_API[label] || fallback;
}

export function fromApiMealPeriod(value) {
  return MEAL_FROM_API[value] || value || "All day";
}

export function fromApiStatus(status) {
  return STATUS_FROM_API[status] || status;
}

export function toApiStatus(status) {
  return STATUS_TO_API[status] || String(status || "").toUpperCase();
}

/**
 * Normalize backend v0.7.0 errors into user-safe messages with exact code/status.
 * Never logs or echoes auth tokens/keys.
 */
export function normalizeSmartComboError(err) {
  const base =
    typeof apiModule.normalizeApiError === "function"
      ? apiModule.normalizeApiError(err)
      : {
          code: err?.response?.data?.error?.code || "UNKNOWN_ERROR",
          message:
            err?.response?.data?.error?.message ||
            err?.message ||
            "Request failed.",
          status: err?.response?.status,
        };
  if (base.code === "PARTNER_AUTH_NOT_CONFIGURED" || base.status === 503) {
    return {
      ...base,
      message:
        base.code === "PARTNER_AUTH_NOT_CONFIGURED"
          ? "Partner authentication is not configured on the backend (set BITESYNC_PARTNER_API_KEY)."
          : base.message,
    };
  }
  if (base.status === 401) {
    return {
      ...base,
      message:
        base.message ||
        "Authentication required. Check your partner key or session token.",
    };
  }
  if (base.status === 403) {
    return {
      ...base,
      message: base.message || "You do not have permission for this action.",
    };
  }
  if (base.code === "COMBO_ALREADY_APPLIED") {
    return {
      ...base,
      message:
        "A combo is already applied to this group. Undo it before applying another.",
    };
  }
  if (base.code === "COMBO_NOT_APPLICABLE") {
    return {
      ...base,
      message:
        base.message ||
        "This combo is no longer eligible (paused, expired, unavailable item, or cart changed).",
    };
  }
  if (base.code === "INVALID_STATE_TRANSITION") {
    return {
      ...base,
      message:
        base.message ||
        "Requested status or price change is not allowed right now (remove from open groups before editing price).",
    };
  }
  if (base.status === 429) {
    const retryAfter = err?.response?.headers?.["retry-after"];
    return {
      ...base,
      retryAfter: retryAfter ? Number(retryAfter) : undefined,
      message: retryAfter
        ? `Rate limit exceeded. Retry after ${retryAfter}s.`
        : "Rate limit exceeded. Please wait before retrying.",
    };
  }
  return base;
}

/**
 * Map a backend ComboDTO into the UI shape while preserving both item IDs
 * (swiggy_item_id for group cart APIs; menu_item_id for manual combo APIs).
 */
export function fromBackendCombo(c) {
  if (!c) return null;
  const items = Array.isArray(c.items) ? c.items : [];
  return {
    id: c.id,
    campus: c.campus_id,
    rid: c.restaurant_id,
    sourceRunId: c.source_run_id ?? null,
    sourcePatternId: c.source_pattern_id ?? null,
    name: c.name || "Smart Combo",
    description: c.description || "",
    explanation: c.explanation || "",
    status: fromApiStatus(c.status),
    apiStatus: c.status,
    size: c.recommended_group_size ?? 2,
    meal: fromApiMealPeriod(c.meal_period),
    apiMealPeriod: c.meal_period || "all",
    originalPaise: c.original_price_paise ?? 0,
    price: c.combo_price_paise ?? 0,
    savingPaise: c.savings_paise ?? 0,
    support: c.support ?? null,
    confidence: c.confidence ?? null,
    lift: c.lift ?? null,
    frequency: c.frequency ?? null,
    eligibleBaskets: c.eligible_baskets ?? null,
    dataSource: c.data_source || "SMART_COMBO_SIMULATION",
    approvalSource: c.approval_source ?? null,
    approvalLabel: c.approval_label ?? null,
    approvedAt: c.approved_at ?? null,
    activatedAt: c.activated_at ?? null,
    pausedAt: c.paused_at ?? null,
    rejectedAt: c.rejected_at ?? null,
    rejectionReason: c.rejection_reason ?? null,
    expiresAt: c.expires_at ?? null,
    createdAt: c.created_at ?? null,
    updatedAt: c.updated_at ?? null,
    parts: items.map((it) => ({
      id: it.swiggy_item_id,
      swiggyItemId: it.swiggy_item_id,
      menuItemId: it.menu_item_id,
      name: it.name || it.swiggy_item_id,
      quantity: it.quantity ?? 1,
      unitPricePaise: it.unit_price_snapshot_paise ?? 0,
      portion: "standard",
      variant: "standard",
    })),
  };
}

export function fromBackendPattern(p) {
  if (!p) return null;
  return {
    id: p.id,
    runId: p.run_id,
    rid: p.restaurant_id,
    patternType: p.pattern_type,
    itemIds: Array.isArray(p.item_ids) ? p.item_ids : [],
    antecedentIds: Array.isArray(p.antecedent_ids) ? p.antecedent_ids : null,
    consequentIds: Array.isArray(p.consequent_ids) ? p.consequent_ids : null,
    itemNames: Array.isArray(p.item_names) ? p.item_names : [],
    frequency: p.frequency ?? 0,
    n: p.eligible_baskets ?? 0,
    support: p.support ?? 0,
    confidence: p.confidence ?? null,
    lift: p.lift ?? null,
    avgGroupSize: p.avg_group_size ?? 1,
    mealPeriodSummary: p.meal_period_summary || {},
    dataSource: p.data_source || "synthetic_demo",
    createdAt: p.created_at ?? null,
  };
}

export function fromBackendSuggestions(payload) {
  const raw = Array.isArray(payload?.suggestions) ? payload.suggestions : [];
  return {
    groupId: payload?.group_id,
    groupStatus: payload?.group_status,
    appliedComboId: payload?.applied_combo_id ?? null,
    dataSource: payload?.data_source || "SMART_COMBO_SIMULATION",
    suggestions: raw.map((s) => ({
      combo: fromBackendCombo(s.combo),
      matchStatus: s.match_status,
      canApply: Boolean(s.can_apply),
      alreadyApplied: Boolean(s.already_applied),
      matchedItems: Array.isArray(s.matched_items) ? s.matched_items : [],
      missingItems: Array.isArray(s.missing_items) ? s.missing_items : [],
      unmatchedCartItemIds: Array.isArray(s.unmatched_cart_item_ids)
        ? s.unmatched_cart_item_ids
        : [],
      matchedUnitCount: s.matched_unit_count ?? 0,
      requiredUnitCount: s.required_unit_count ?? 0,
      eligibleFoodPaise: s.eligible_food_paise ?? 0,
      estimatedDiscountPaise: s.estimated_discount_paise ?? 0,
    })),
  };
}

/**
 * Pass through exact integer-paise backend post-combo totals without
 * performing any client-side discount arithmetic.
 */
export function fromBackendComboSavings(payload) {
  if (!payload || !payload.combo_applied) {
    return {
      groupId: payload?.group_id ?? null,
      groupStatus: payload?.group_status ?? null,
      comboApplied: false,
      snapshot: Boolean(payload?.snapshot),
      dataSource: payload?.data_source || "SMART_COMBO_SIMULATION",
      disclaimer:
        payload?.disclaimer ||
        "No combo applied yet. Delivery savings remain illustrative only.",
    };
  }
  return {
    groupId: payload.group_id,
    groupStatus: payload.group_status,
    comboApplied: true,
    snapshot: Boolean(payload.snapshot),
    snapshotId: payload.snapshot_id ?? null,
    computedAt: payload.computed_at ?? null,
    appliedAt: payload.applied_at ?? null,
    currency: payload.currency || "INR",
    comboId: payload.combo_id,
    comboName: payload.combo_name,
    comboOriginalPricePaise: payload.combo_original_price_paise,
    comboPricePaise: payload.combo_price_paise,
    configuredDiscountPaise: payload.configured_discount_paise,
    eligibleFoodPaise: payload.eligible_food_paise,
    appliedDiscountPaise: payload.applied_discount_paise,
    foodSubtotalBeforeDiscountPaise: payload.food_subtotal_before_discount_paise,
    foodSubtotalAfterDiscountPaise: payload.food_subtotal_after_discount_paise,
    sharedChargePaise: payload.shared_charge_paise,
    sharedChargeSource: payload.shared_charge_source,
    soloFeeAssumedPaise: payload.solo_fee_assumed_paise,
    soloFeeSource: payload.solo_fee_source,
    finalGroupTotalPaise: payload.final_group_total_paise,
    totalSoloBaselinePaise: payload.total_solo_baseline_paise,
    totalEstimatedSavingsPaise: payload.total_estimated_savings_paise,
    discountRemainderPaise: payload.discount_remainder_paise,
    tieBreakRule: payload.tie_break_rule,
    dataSource: payload.data_source,
    actualDeliverySavingsStatus: payload.actual_delivery_savings_status,
    approvalLabel: payload.approval_label,
    disclaimer: payload.disclaimer,
    members: Array.isArray(payload.members) ? payload.members : [],
  };
}

async function partnerRequest(
  path,
  { method = "GET", data, params, partnerKey = getPartnerKey(), signal } = {},
) {
  const key = String(partnerKey || "").trim();
  if (!key) {
    const err = new Error(
      "Enter a valid backend X-Partner-Key to access Partner endpoints.",
    );
    err.code = "PARTNER_KEY_REQUIRED";
    err.status = 401;
    throw err;
  }
  try {
    const res = await getPartnerHttp().request({
      url: "/api/" + path,
      method,
      data,
      params,
      signal,
      headers: {
        "X-Partner-Key": key,
      },
    });
    return res.data;
  } catch (err) {
    const normalized = normalizeSmartComboError(err);
    throw Object.assign(new Error(normalized.message), normalized, {
      offline: !err?.response,
    });
  }
}

export const smartComboApi = {
  // --- Student / Demo endpoints (X-Demo-Token, no X-Partner-Key) -----------
  async listActiveCombos({ restaurantId, campusId, signal } = {}) {
    const params = new URLSearchParams();
    if (restaurantId) params.set("restaurant_id", restaurantId);
    if (campusId) params.set("campus_id", campusId);
    const qs = params.toString();
    const res = await server.request(
      "combos" + (qs ? "?" + qs : ""),
      undefined,
      undefined,
      "GET",
      true,
      signal,
    );
    return {
      role: res.role,
      count: res.count ?? 0,
      combos: (res.combos || []).map(fromBackendCombo),
    };
  },

  async getActiveCombo(comboId, signal) {
    const res = await server.request(
      "combos/" + encodeURIComponent(comboId),
      undefined,
      undefined,
      "GET",
      true,
      signal,
    );
    return fromBackendCombo(res);
  },

  // --- Read-only Swiggy MCP status & coupons (honest fallback/unavailable) -
  async getSwiggyStatus(signal) {
    return server.request(
      "integrations/swiggy/status",
      undefined,
      undefined,
      "GET",
      true,
      signal,
    );
  },

  async fetchSwiggyCoupons(restaurantId, signal) {
    const params = new URLSearchParams({ restaurant_id: restaurantId });
    return server.request(
      "integrations/swiggy/coupons?" + params.toString(),
      undefined,
      undefined,
      "GET",
      true,
      signal,
    );
  },

  // --- Group Member endpoints (X-Member-Token) -----------------------------
  async getGroupComboSuggestions(groupId, memberToken, signal) {
    const res = await server.request(
      "groups/" + encodeURIComponent(groupId) + "/combo-suggestions",
      undefined,
      memberToken,
      "GET",
      false,
      signal,
    );
    return fromBackendSuggestions(res);
  },

  async applyComboToGroup(groupId, comboId, memberToken) {
    const res = await server.request(
      "groups/" + encodeURIComponent(groupId) + "/apply-combo",
      { combo_id: comboId },
      memberToken,
      "POST",
      false,
    );
    return fromBackendComboSavings(res);
  },

  async removeAppliedCombo(groupId, memberToken) {
    return server.request(
      "groups/" + encodeURIComponent(groupId) + "/apply-combo",
      undefined,
      memberToken,
      "DELETE",
      false,
    );
  },

  async getGroupComboSavings(groupId, memberToken, signal) {
    const res = await server.request(
      "groups/" + encodeURIComponent(groupId) + "/combo-savings",
      undefined,
      memberToken,
      "GET",
      false,
      signal,
    );
    return fromBackendComboSavings(res);
  },

  async recordSimulatedCompletion(groupId, mealPeriod, ownerToken) {
    return server.request(
      "groups/" + encodeURIComponent(groupId) + "/record-simulated-completion",
      { meal_period: toApiMealPeriod(mealPeriod, "dinner") },
      ownerToken,
      "POST",
      false,
    );
  },

  // --- Partner endpoints (X-Partner-Key strictly isolated) -----------------
  async analyzeRestaurant(
    restaurantId,
    {
      minEligibleBaskets = 50,
      minCooccurrence = 10,
      minSupport = 0.05,
      minConfidence = 0.5,
      minLift = 1.1,
      maxItemsetSize = 4,
      discountPercent = 12,
      maxRecommendations = 10,
    } = {},
    partnerKey,
  ) {
    return partnerRequest("combos/analyze", {
      method: "POST",
      partnerKey,
      data: {
        restaurant_id: restaurantId,
        min_eligible_baskets: Number(minEligibleBaskets),
        min_cooccurrence: Number(minCooccurrence),
        min_support: Number(minSupport),
        min_confidence: Number(minConfidence),
        min_lift: Number(minLift),
        max_itemset_size: Number(maxItemsetSize),
        discount_percent: Number(discountPercent),
        max_recommendations: Number(maxRecommendations),
      },
    });
  },

  async listPartnerCombos({ restaurantId, campusId, status, partnerKey } = {}) {
    const params = {};
    if (restaurantId) params.restaurant_id = restaurantId;
    if (campusId) params.campus_id = campusId;
    if (status) params.status = toApiStatus(status);
    const res = await partnerRequest("combos", { params, partnerKey });
    return {
      role: res.role,
      count: res.count ?? 0,
      combos: (res.combos || []).map(fromBackendCombo),
    };
  },

  async listRecommendations({ restaurantId, partnerKey } = {}) {
    const params = restaurantId ? { restaurant_id: restaurantId } : undefined;
    const res = await partnerRequest("combos/recommendations", {
      params,
      partnerKey,
    });
    return {
      dataSource: res.data_source,
      count: res.count ?? 0,
      recommendations: (res.recommendations || []).map(fromBackendCombo),
    };
  },

  async listPatterns({ restaurantId, patternType, limit = 100, partnerKey } = {}) {
    const params = { limit };
    if (restaurantId) params.restaurant_id = restaurantId;
    if (patternType) params.pattern_type = patternType;
    const res = await partnerRequest("combos/patterns", { params, partnerKey });
    return {
      dataSource: res.data_source,
      count: res.count ?? 0,
      patterns: (res.patterns || []).map(fromBackendPattern),
    };
  },

  async createManualCombo(
    {
      restaurantId,
      name,
      items,
      comboPricePaise,
      description = "",
      recommendedGroupSize = 2,
      mealPeriod = "all",
      expiresAt,
    },
    partnerKey,
  ) {
    const data = {
      restaurant_id: restaurantId,
      name: String(name || "").trim(),
      items: items.map((it) => ({
        menu_item_id: it.menuItemId || it.menu_item_id,
        quantity: Number(it.quantity),
      })),
      combo_price_paise: Number(comboPricePaise),
      description,
      recommended_group_size: Number(recommendedGroupSize),
      meal_period: toApiMealPeriod(mealPeriod, "all"),
    };
    if (expiresAt) data.expires_at = expiresAt;
    const res = await partnerRequest("combos", {
      method: "POST",
      data,
      partnerKey,
    });
    return fromBackendCombo(res);
  },

  async submitComboForReview(comboId, partnerKey) {
    const res = await partnerRequest(
      "combos/" + encodeURIComponent(comboId) + "/submit-review",
      { method: "POST", partnerKey },
    );
    return fromBackendCombo(res);
  },

  async updateComboPrice(comboId, comboPricePaise, partnerKey) {
    const res = await partnerRequest(
      "combos/" + encodeURIComponent(comboId) + "/price",
      {
        method: "PATCH",
        data: { combo_price_paise: Number(comboPricePaise) },
        partnerKey,
      },
    );
    return fromBackendCombo(res);
  },

  async updateComboName(comboId, name, partnerKey) {
    const res = await partnerRequest(
      "combos/" + encodeURIComponent(comboId) + "/name",
      {
        method: "PATCH",
        data: { name: String(name || "").trim() },
        partnerKey,
      },
    );
    return fromBackendCombo(res);
  },

  async approveCombo(comboId, partnerKey) {
    const res = await partnerRequest(
      "combos/" + encodeURIComponent(comboId) + "/approve",
      { method: "POST", partnerKey },
    );
    return fromBackendCombo(res);
  },

  async rejectCombo(comboId, reason = "", partnerKey) {
    const res = await partnerRequest(
      "combos/" + encodeURIComponent(comboId) + "/reject",
      { method: "POST", data: { reason: String(reason || "") }, partnerKey },
    );
    return fromBackendCombo(res);
  },

  async activateCombo(comboId, partnerKey) {
    const res = await partnerRequest(
      "combos/" + encodeURIComponent(comboId) + "/activate",
      { method: "POST", partnerKey },
    );
    return fromBackendCombo(res);
  },

  async pauseCombo(comboId, partnerKey) {
    const res = await partnerRequest(
      "combos/" + encodeURIComponent(comboId) + "/pause",
      { method: "POST", partnerKey },
    );
    return fromBackendCombo(res);
  },

  async getAnalyticsBundle(period = "30d", partnerKey) {
    const params = { period };
    const [overview, restaurants, mealPeriods, groupSizes] = await Promise.all([
      partnerRequest("analytics/overview", { params, partnerKey }),
      partnerRequest("analytics/restaurants", { params, partnerKey }),
      partnerRequest("analytics/meal-periods", { params, partnerKey }),
      partnerRequest("analytics/group-sizes", { params, partnerKey }),
    ]);
    return { overview, restaurants, mealPeriods, groupSizes };
  },
};
