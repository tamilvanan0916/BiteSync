/**
 * Fair Bill Splitting Engine (Integer Paise + Largest Remainder Allocation).
 *
 * Rules:
 * - All monetary values are integer paise.
 * - Members with 0 items are excluded (counted: false, "Not counted – No items in cart").
 * - Shared delivery charges are divided equally among participating diners.
 * - Common discounts are distributed proportionally to individual food subtotals.
 * - Rounding uses largest remainder (Hamilton) allocation so sums match exactly.
 */

export const SIMULATED_SHARED_DELIVERY_PAISE = 3000; // ₹30
export const ASSUMED_SOLO_DELIVERY_PAISE = 3000; // ₹30

/**
 * Allocate an integer `totalAmount` across `weights` using largest remainder method.
 * @param {number} totalAmount Integer paise to distribute
 * @param {number[]} weights Non-negative numeric weights (e.g. food subtotals or 1s for equal)
 * @returns {number[]} Integer paise allocations summing exactly to `totalAmount`
 */
export function allocateLargestRemainder(totalAmount, weights) {
  if (!weights.length) return [];
  const totalWeight = weights.reduce((acc, w) => acc + Math.max(0, w), 0);
  if (totalAmount <= 0 || totalWeight <= 0) {
    return weights.map(() => 0);
  }

  const exactShares = weights.map((w) => (totalAmount * Math.max(0, w)) / totalWeight);
  const floors = exactShares.map((s) => Math.floor(s));
  let remainder = totalAmount - floors.reduce((acc, f) => acc + f, 0);

  const indexedRemainders = exactShares
    .map((s, idx) => ({ idx, frac: s - floors[idx] }))
    .sort((a, b) => b.frac - a.frac || a.idx - b.idx);

  const result = [...floors];
  for (let i = 0; i < remainder; i += 1) {
    result[indexedRemainders[i].idx] += 1;
  }
  return result;
}

/**
 * Compute full group bill split and illustrative savings.
 *
 * @param {Object} params
 * @param {Array<{id: string, name: string, isHost?: boolean}>} params.members
 * @param {Array<{id: string, memberId: string, pricePaise: number, quantity: number}>} params.items
 * @param {number} [params.sharedDeliveryPaise=3000]
 * @param {number} [params.discountPaise=0]
 * @param {number} [params.taxPaise=0]
 * @param {'item_wise' | 'equal'} [params.splitMode='item_wise']
 * @param {number} [params.soloDeliveryPaise=3000]
 */
export function calculateBillSplit({
  members = [],
  items = [],
  sharedDeliveryPaise = SIMULATED_SHARED_DELIVERY_PAISE,
  discountPaise = 0,
  discountWeights,
  taxPaise = 0,
  splitMode = 'item_wise',
  soloDeliveryPaise = ASSUMED_SOLO_DELIVERY_PAISE,
}) {
  // 1. Compute food subtotal per member
  const memberSubtotals = new Map();
  members.forEach((m) => memberSubtotals.set(m.id, 0));

  items.forEach((item) => {
    const qty = Math.max(0, Math.round(item.quantity || 0));
    const price = Math.max(0, Math.round(item.pricePaise || 0));
    const current = memberSubtotals.get(item.memberId) ?? 0;
    memberSubtotals.set(item.memberId, current + price * qty);
  });

  const activeMembers = members.filter((m) => (memberSubtotals.get(m.id) || 0) > 0);
  const foodSubtotalPaise = activeMembers.reduce(
    (sum, m) => sum + (memberSubtotals.get(m.id) || 0),
    0
  );

  // If no items in cart, everyone pays 0
  if (activeMembers.length === 0 || foodSubtotalPaise === 0) {
    return {
      splitMode,
      foodSubtotalPaise: 0,
      sharedDeliveryPaise: 0,
      taxPaise: 0,
      discountPaise: 0,
      finalGroupTotalPaise: 0,
      activeMemberCount: 0,
      savings: {
        estimated: true,
        estimatedTotalSavingsPaise: 0,
        deliverySavingsPaise: 0,
        discountSavingsPaise: 0,
        soloComparisonTotalPaise: 0,
        sharedChargeSource: 'simulated',
        sharedChargeLabel: 'Simulated shared delivery charge – ₹30',
        soloFeeSource: 'assumption',
        soloFeeLabel: 'Assumed solo delivery fee – ₹30 (not a Swiggy quote)',
        actualSavingsStatus: 'not_available',
      },
      memberBreakdowns: members.map((m) => ({
        memberId: m.id,
        memberName: m.name,
        isHost: Boolean(m.isHost),
        counted: false,
        reason: 'Not counted – No items in cart',
        foodSubtotalPaise: 0,
        deliverySharePaise: 0,
        taxSharePaise: 0,
        discountSharePaise: 0,
        payablePaise: 0,
        estimatedSavingsPaise: 0,
      })),
    };
  }

  const effectiveDelivery = Math.max(0, Math.round(sharedDeliveryPaise));
  const effectiveTax = Math.max(0, Math.round(taxPaise));
  const maxDiscount = foodSubtotalPaise + effectiveDelivery + effectiveTax;
  const effectiveDiscount = Math.min(Math.max(0, Math.round(discountPaise)), maxDiscount);

  const finalGroupTotalPaise =
    foodSubtotalPaise + effectiveDelivery + effectiveTax - effectiveDiscount;

  // Allocate delivery equally among active members
  const equalWeights = activeMembers.map(() => 1);
  const deliveryShares = allocateLargestRemainder(effectiveDelivery, equalWeights);

  // Allocate tax & discount proportionally to food subtotal
  const foodWeights = activeMembers.map((m) => memberSubtotals.get(m.id) || 0);
  const taxShares = allocateLargestRemainder(effectiveTax, foodWeights);
  const discountShares = allocateLargestRemainder(effectiveDiscount, discountWeights ? activeMembers.map(m=>discountWeights[members.indexOf(m)]) : foodWeights);

  // Equal split shares of final total
  const equalTotalShares = allocateLargestRemainder(finalGroupTotalPaise, equalWeights);

  // Solo comparison: each active member pays their food + assumed solo delivery + proportional tax
  const soloTotalPaise =
    foodSubtotalPaise + effectiveTax + activeMembers.length * soloDeliveryPaise;
  const estimatedTotalSavingsPaise = Math.max(0, soloTotalPaise - finalGroupTotalPaise);
  const deliverySavingsPaise = Math.max(
    0,
    activeMembers.length * soloDeliveryPaise - effectiveDelivery
  );

  const activeMap = new Map();
  activeMembers.forEach((m, idx) => {
    const food = memberSubtotals.get(m.id) || 0;
    const deliveryShare = deliveryShares[idx];
    const taxShare = taxShares[idx];
    const discountShare = discountShares[idx];

    const payablePaise =
      splitMode === 'equal'
        ? equalTotalShares[idx]
        : food + deliveryShare + taxShare - discountShare;

    const soloEstimateForMember = food + taxShare + soloDeliveryPaise;
    const memberSavings = Math.max(0, soloEstimateForMember - payablePaise);

    activeMap.set(m.id, {
      memberId: m.id,
      memberName: m.name,
      isHost: Boolean(m.isHost),
      counted: true,
      reason: null,
      foodSubtotalPaise: food,
      deliverySharePaise: splitMode === 'equal' ? deliveryShare : deliveryShare,
      taxSharePaise: taxShare,
      discountSharePaise: discountShare,
      payablePaise,
      estimatedSavingsPaise: memberSavings,
    });
  });

  const memberBreakdowns = members.map((m) => {
    if (activeMap.has(m.id)) {
      return activeMap.get(m.id);
    }
    return {
      memberId: m.id,
      memberName: m.name,
      isHost: Boolean(m.isHost),
      counted: false,
      reason: 'Not counted – No items in cart',
      foodSubtotalPaise: 0,
      deliverySharePaise: 0,
      taxSharePaise: 0,
      discountSharePaise: 0,
      payablePaise: 0,
      estimatedSavingsPaise: 0,
    };
  });

  return {
    splitMode,
    foodSubtotalPaise,
    sharedDeliveryPaise: effectiveDelivery,
    taxPaise: effectiveTax,
    discountPaise: effectiveDiscount,
    finalGroupTotalPaise,
    activeMemberCount: activeMembers.length,
    savings: {
      estimated: true,
      estimatedTotalSavingsPaise,
      deliverySavingsPaise,
      discountSavingsPaise: effectiveDiscount,
      soloComparisonTotalPaise: soloTotalPaise,
      sharedChargeSource: 'simulated',
      sharedChargeLabel: 'Simulated shared delivery charge – ₹30',
      soloFeeSource: 'assumption',
      soloFeeLabel: 'Assumed solo delivery fee – ₹30 (not a Swiggy quote)',
      actualSavingsStatus: 'not_available',
    },
    memberBreakdowns,
  };
}
