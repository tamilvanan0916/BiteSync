import {
  MOCK_COUPONS,
  MOCK_RESTAURANTS,
  DEFAULT_CAMPUS,
} from '../data/mockData';
import { calculateBillSplit, SIMULATED_SHARED_DELIVERY_PAISE } from '../utils/billSplit';

const STORAGE_KEY = 'bitesync_mock_state_v1';
const MAX_GROUP_SIZE = 10;

export const TRACKING_STAGES = [
  'Order confirmed',
  'Restaurant preparing food',
  'Ready for pickup',
  'Out for delivery',
  'Delivered',
];

function createError(code, message, status = 400) {
  return { code, message, status };
}

function generateLocalDemoCode() {
  const chars = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789';
  let suffix = '';
  for (let i = 0; i < 4; i += 1) {
    suffix += chars.charAt(Math.floor(Math.random() * chars.length));
  }
  return `DEMO-${suffix}`;
}

function getDefaultState() {
  return {
    groups: {},
    activeGroupId: null,
    activeMemberId: null,
    orders: [],
  };
}

function loadState() {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return getDefaultState();
    const parsed = JSON.parse(raw);
    return {
      ...getDefaultState(),
      ...parsed,
    };
  } catch {
    return getDefaultState();
  }
}

function saveState(state) {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(state));
  } catch {
    // ignore storage quota errors in restricted environments
  }
}

function findMenuItem(restaurantId, itemId) {
  const restaurant = MOCK_RESTAURANTS.find((r) => r.id === restaurantId);
  if (!restaurant) return null;
  return restaurant.menu.find((m) => m.id === itemId) || null;
}

export const mockService = {
  async healthCheck() {
    return {
      status: 'ok',
      mode: 'mock',
      data_source: 'simulated',
    };
  },

  async searchRestaurants({ q = '', category = 'All', vegOnly = false, offerOnly = false, maxBudgetPaise = null, sortBy = 'rating' } = {}) {
    const query = q.trim().toLowerCase();
    let list = MOCK_RESTAURANTS.filter((r) => {
      if (category && category !== 'All') {
        const hasCat =
          r.cuisines.includes(category) || r.menu.some((m) => m.category === category);
        if (!hasCat) return false;
      }
      if (vegOnly && !r.isVegOnly && !r.menu.some((m) => m.isVeg)) return false;
      if (offerOnly && !r.hasOffer) return false;
      if (maxBudgetPaise && r.priceForTwoPaise > maxBudgetPaise * 2) return false;
      if (query) {
        const inName = r.name.toLowerCase().includes(query);
        const inCuisine = r.cuisines.some((c) => c.toLowerCase().includes(query));
        const inMenu = r.menu.some((m) => m.name.toLowerCase().includes(query));
        if (!inName && !inCuisine && !inMenu) return false;
      }
      return true;
    });

    if (sortBy === 'deliveryTime') {
      list = [...list].sort((a, b) => a.deliveryTimeMins - b.deliveryTimeMins);
    } else if (sortBy === 'priceLow') {
      list = [...list].sort((a, b) => a.priceForTwoPaise - b.priceForTwoPaise);
    } else {
      list = [...list].sort((a, b) => b.rating - a.rating);
    }

    return {
      restaurants: list,
      data_source: 'simulated',
      fetched_at: new Date().toISOString(),
    };
  },

  async getRestaurantMenu(restaurantId) {
    const restaurant = MOCK_RESTAURANTS.find((r) => r.id === restaurantId);
    if (!restaurant) {
      throw createError('NOT_FOUND', 'Restaurant not found.', 404);
    }
    return {
      restaurant,
      menu: restaurant.menu,
      coupons: MOCK_COUPONS,
      data_source: 'simulated',
      fetched_at: new Date().toISOString(),
    };
  },

  async getCoupons(restaurantId) {
    return {
      coupons: MOCK_COUPONS.filter(
        (c) => !c.restaurantIds || c.restaurantIds.includes(restaurantId)
      ),
      data_source: 'simulated',
    };
  },

  async createGroup({
    groupName,
    displayName,
    campus = DEFAULT_CAMPUS,
    restaurantId,
    collectionPoint = 'Main Gate Security Desk',
    maxMembers = MAX_GROUP_SIZE,
  }) {
    const cleanHost = (displayName || '').trim();
    const cleanGroup = (groupName || '').trim();
    if (!cleanHost || !cleanGroup || !restaurantId) {
      throw createError('VALIDATION_ERROR', 'Group name, host name, and restaurant are required.', 422);
    }
    const restaurant = MOCK_RESTAURANTS.find((r) => r.id === restaurantId);
    if (!restaurant) {
      throw createError('NOT_FOUND', 'Selected restaurant was not found.', 404);
    }
    if (!restaurant.isAvailable) {
      throw createError('PROVIDER_UNAVAILABLE', 'This restaurant is currently unavailable for group orders.', 503);
    }

    const cappedMax = Math.min(Math.max(2, Number(maxMembers) || MAX_GROUP_SIZE), MAX_GROUP_SIZE);
    const state = loadState();
    const groupId = `grp_${Date.now()}`;
    const hostId = `mem_${Date.now()}`;
    const joinCode = generateLocalDemoCode();

    const newGroup = {
      id: groupId,
      name: cleanGroup,
      campus,
      restaurantId,
      restaurantName: restaurant.name,
      collectionPoint,
      maxMembers: cappedMax,
      joinCode,
      isLocalDemoCode: true,
      status: 'open', // open | closed | ordered
      hostMemberId: hostId,
      splitMode: 'item_wise',
      appliedCouponCode: null,
      createdAt: new Date().toISOString(),
      members: [
        {
          id: hostId,
          name: cleanHost,
          isHost: true,
          isReady: false,
          joinedAt: new Date().toISOString(),
        },
      ],
      items: [],
      trackingStageIndex: 0,
    };

    state.groups[groupId] = newGroup;
    state.activeGroupId = groupId;
    state.activeMemberId = hostId;
    saveState(state);

    return {
      group: newGroup,
      memberId: hostId,
      memberToken: `mock-token-${hostId}`,
    };
  },

  async previewGroupByCode(joinCode) {
    const normalized = (joinCode || '').trim().toUpperCase();
    if (!normalized) {
      throw createError('INVALID_JOIN_CODE', 'Please enter a group invitation code.', 400);
    }
    const state = loadState();
    const group = Object.values(state.groups).find(
      (g) => g.joinCode.toUpperCase() === normalized
    );
    if (!group) {
      throw createError(
        'INVALID_JOIN_CODE',
        'Invalid or expired invitation code. Remember: local demo codes only work in this browser.',
        400
      );
    }
    return {
      id: group.id,
      name: group.name,
      campus: group.campus,
      restaurantId: group.restaurantId,
      restaurantName: group.restaurantName,
      collectionPoint: group.collectionPoint,
      memberCount: group.members.length,
      maxMembers: group.maxMembers,
      status: group.status,
      members: group.members,
    };
  },

  async joinGroup({ joinCode, displayName }) {
    const normalized = (joinCode || '').trim().toUpperCase();
    const cleanName = (displayName || '').trim();
    if (!normalized || !cleanName) {
      throw createError('VALIDATION_ERROR', 'Invitation code and display name are required.', 422);
    }

    const state = loadState();
    const group = Object.values(state.groups).find(
      (g) => g.joinCode.toUpperCase() === normalized
    );
    if (!group) {
      throw createError(
        'INVALID_JOIN_CODE',
        'Invalid or expired invitation code.',
        400
      );
    }
    if (group.status !== 'open') {
      throw createError(
        'FORBIDDEN',
        'This group is closed and no longer accepting new members.',
        403
      );
    }
    if (group.members.length >= group.maxMembers || group.members.length >= MAX_GROUP_SIZE) {
      throw createError(
        'GROUP_FULL',
        `This group has reached its maximum limit of ${group.maxMembers} members.`,
        409
      );
    }
    const duplicate = group.members.some(
      (m) => m.name.toLowerCase() === cleanName.toLowerCase()
    );
    if (duplicate) {
      throw createError(
        'DISPLAY_NAME_TAKEN',
        `The name "${cleanName}" is already taken in this group.`,
        409
      );
    }

    const memberId = `mem_${Date.now()}_${Math.floor(Math.random() * 1000)}`;
    const newMember = {
      id: memberId,
      name: cleanName,
      isHost: false,
      isReady: false,
      joinedAt: new Date().toISOString(),
    };

    group.members.push(newMember);
    state.activeGroupId = group.id;
    state.activeMemberId = memberId;
    saveState(state);

    return {
      group,
      memberId,
      memberToken: `mock-token-${memberId}`,
    };
  },

  async addSimulatedMember(groupId, displayName) {
    const state = loadState();
    const group = state.groups[groupId];
    if (!group) throw createError('NOT_FOUND', 'Group not found.', 404);
    const result = await this.joinGroup({ joinCode: group.joinCode, displayName });
    return result;
  },

  async getGroup(groupId) {
    const state = loadState();
    const group = state.groups[groupId];
    if (!group) {
      throw createError('NOT_FOUND', 'Group not found.', 404);
    }
    return group;
  },

  async getActiveSession() {
    const state = loadState();
    const group = state.activeGroupId ? state.groups[state.activeGroupId] : null;
    return {
      group,
      activeMemberId: state.activeMemberId,
      orders: state.orders,
    };
  },

  async switchActiveMember(groupId, memberId) {
    const state = loadState();
    const group = state.groups[groupId];
    if (!group) throw createError('NOT_FOUND', 'Group not found.', 404);
    const exists = group.members.some((m) => m.id === memberId);
    if (!exists) throw createError('NOT_FOUND', 'Member not found in group.', 404);
    state.activeMemberId = memberId;
    saveState(state);
    return group;
  },

  async toggleMemberReady(groupId, memberId) {
    const state = loadState();
    const group = state.groups[groupId];
    if (!group) throw createError('NOT_FOUND', 'Group not found.', 404);
    group.members = group.members.map((m) =>
      m.id === memberId ? { ...m, isReady: !m.isReady } : m
    );
    saveState(state);
    return group;
  },

  async addItemToCart(groupId, { swiggyItemId, quantity = 1, memberId, restaurantId }) {
    const state = loadState();
    const group = state.groups[groupId];
    if (!group) throw createError('NOT_FOUND', 'Group not found.', 404);

    if (restaurantId && restaurantId !== group.restaurantId) {
      throw createError(
        'ITEM_NOT_IN_RESTAURANT',
        `This group is ordering from ${group.restaurantName}. You cannot mix items from another restaurant.`,
        422
      );
    }

    const menuItem = findMenuItem(group.restaurantId, swiggyItemId);
    if (!menuItem) {
      throw createError(
        'ITEM_NOT_IN_RESTAURANT',
        'This item does not belong to the group’s selected restaurant.',
        422
      );
    }

    const targetMemberId = memberId || state.activeMemberId || group.hostMemberId;
    const qty = Math.max(1, Math.round(quantity));

    const existing = group.items.find(
      (i) => i.swiggyItemId === swiggyItemId && i.memberId === targetMemberId
    );
    if (existing) {
      existing.quantity += qty;
    } else {
      group.items.push({
        id: `cart_${Date.now()}_${Math.floor(Math.random() * 1000)}`,
        swiggyItemId,
        name: menuItem.name,
        pricePaise: menuItem.pricePaise,
        isVeg: menuItem.isVeg,
        image: menuItem.image,
        memberId: targetMemberId,
        quantity: qty,
        addedAt: new Date().toISOString(),
      });
    }

    saveState(state);
    return group;
  },

  async updateCartItemQuantity(groupId, itemId, quantity) {
    const state = loadState();
    const group = state.groups[groupId];
    if (!group) throw createError('NOT_FOUND', 'Group not found.', 404);

    const qty = Math.round(quantity);
    if (qty <= 0) {
      group.items = group.items.filter((i) => i.id !== itemId);
    } else {
      group.items = group.items.map((i) =>
        i.id === itemId ? { ...i, quantity: qty } : i
      );
    }
    saveState(state);
    return group;
  },

  async removeCartItem(groupId, itemId) {
    const state = loadState();
    const group = state.groups[groupId];
    if (!group) throw createError('NOT_FOUND', 'Group not found.', 404);
    group.items = group.items.filter((i) => i.id !== itemId);
    saveState(state);
    return group;
  },

  async setSplitMode(groupId, splitMode) {
    const state = loadState();
    const group = state.groups[groupId];
    if (!group) throw createError('NOT_FOUND', 'Group not found.', 404);
    group.splitMode = splitMode === 'equal' ? 'equal' : 'item_wise';
    saveState(state);
    return group;
  },

  async applyCoupon(groupId, couponCode) {
    const state = loadState();
    const group = state.groups[groupId];
    if (!group) throw createError('NOT_FOUND', 'Group not found.', 404);

    if (!couponCode) {
      group.appliedCouponCode = null;
      saveState(state);
      return group;
    }

    const coupon = MOCK_COUPONS.find(
      (c) => c.code.toUpperCase() === couponCode.trim().toUpperCase()
    );
    if (!coupon) {
      throw createError('VALIDATION_ERROR', 'Coupon code is not valid.', 422);
    }

    const subtotal = group.items.reduce((s, i) => s + i.pricePaise * i.quantity, 0);
    if (subtotal < coupon.minOrderPaise) {
      throw createError(
        'VALIDATION_ERROR',
        `Add ₹${Math.ceil((coupon.minOrderPaise - subtotal) / 100)} more to apply ${coupon.code}.`,
        422
      );
    }

    group.appliedCouponCode = coupon.code;
    saveState(state);
    return group;
  },

  computeGroupBill(group) {
    if (!group) return null;
    const subtotal = group.items.reduce((s, i) => s + i.pricePaise * i.quantity, 0);
    let discountPaise = 0;
    if (group.appliedCouponCode) {
      const coupon = MOCK_COUPONS.find((c) => c.code === group.appliedCouponCode);
      if (coupon && subtotal >= coupon.minOrderPaise) {
        if (coupon.discountType === 'flat') {
          discountPaise = coupon.discountPaise;
        } else if (coupon.discountType === 'percent') {
          discountPaise = Math.min(
            Math.round((subtotal * coupon.percent) / 100),
            coupon.maxDiscountPaise
          );
        }
      }
    }

    return calculateBillSplit({
      members: group.members,
      items: group.items,
      sharedDeliveryPaise: SIMULATED_SHARED_DELIVERY_PAISE,
      discountPaise,
      taxPaise: 0,
      splitMode: group.splitMode || 'item_wise',
    });
  },

  async confirmSimulatedOrder(groupId) {
    const state = loadState();
    const group = state.groups[groupId];
    if (!group) throw createError('NOT_FOUND', 'Group not found.', 404);
    if (!group.items.length) {
      throw createError('VALIDATION_ERROR', 'Cannot confirm an empty cart.', 422);
    }

    const bill = this.computeGroupBill(group);
    group.status = 'ordered';
    group.trackingStageIndex = 0;

    const existingOrder = state.orders.find((o) => o.groupId === groupId);
    if (!existingOrder) {
      const hostBreakdown = bill.memberBreakdowns.find(
        (m) => m.memberId === (state.activeMemberId || group.hostMemberId)
      );
      state.orders.unshift({
        id: `ord_${Date.now()}`,
        groupId: group.id,
        isSample: false,
        dateLabel: 'Today',
        month: 'Dec',
        restaurantName: group.restaurantName,
        groupName: group.name,
        memberCount: bill.activeMemberCount,
        groupTotalPaise: bill.finalGroupTotalPaise,
        userSpendPaise: hostBreakdown?.payablePaise || bill.finalGroupTotalPaise,
        estimatedSavingsPaise: bill.savings.estimatedTotalSavingsPaise,
        status: TRACKING_STAGES[0],
        collectionPoint: group.collectionPoint,
        createdAt: new Date().toISOString(),
      });
    }

    saveState(state);
    return {
      group,
      trackingStageIndex: group.trackingStageIndex,
      status: TRACKING_STAGES[group.trackingStageIndex],
    };
  },

  async advanceTracking(groupId) {
    const state = loadState();
    const group = state.groups[groupId];
    if (!group) throw createError('NOT_FOUND', 'Group not found.', 404);
    const nextIdx = Math.min((group.trackingStageIndex || 0) + 1, TRACKING_STAGES.length - 1);
    group.trackingStageIndex = nextIdx;

    const order = state.orders.find((o) => o.groupId === groupId);
    if (order) {
      order.status = TRACKING_STAGES[nextIdx];
    }

    saveState(state);
    return {
      trackingStageIndex: nextIdx,
      status: TRACKING_STAGES[nextIdx],
      stages: TRACKING_STAGES,
      simulated: true,
    };
  },

  async closeGroup(groupId) {
    const state = loadState();
    const group = state.groups[groupId];
    if (!group) throw createError('NOT_FOUND', 'Group not found.', 404);
    group.status = 'closed';
    saveState(state);
    return group;
  },

  async leaveActiveGroup() {
    const state = loadState();
    state.activeGroupId = null;
    state.activeMemberId = null;
    saveState(state);
  },

  /**
   * Seeds a realistic 2-member demo group matching the prompt's ₹313 bill-split example
   * if the user clicks "Load Demo Group" on the Group Cart or Landing Page.
   */
  async seedSampleGroup() {
    const created = await this.createGroup({
      groupName: 'Vel Tech Hackathon Squad',
      displayName: 'Yuvashri',
      campus: DEFAULT_CAMPUS,
      restaurantId: 'rest_1',
      collectionPoint: 'CSE Block Foyer',
      maxMembers: 10,
    });
    const groupId = created.group.id;
    const hostId = created.memberId;
    const joined = await this.addSimulatedMember(groupId, 'Tamilvanan');
    const secondId = joined.memberId;

    // Member 1: ₹149 (Paneer 65 Biryani), Member 2: ₹174 (Classic Chicken Dum Biryani)
    await this.addItemToCart(groupId, {
      swiggyItemId: 'item_102',
      quantity: 1,
      memberId: hostId,
    });
    await this.addItemToCart(groupId, {
      swiggyItemId: 'item_101',
      quantity: 1,
      memberId: secondId,
    });
    await this.applyCoupon(groupId, 'GROUP40');

    // Switch back to host as active member
    await this.switchActiveMember(groupId, hostId);
    return this.getGroup(groupId);
  },
};
