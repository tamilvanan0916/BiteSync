/**
 * Illustrative demo metadata and Asia/Kolkata operating-hours helpers.
 *
 * All descriptions, locations, and operating hours defined here are clearly
 * labelled illustrative demo details for the simulated catalog. No real-world
 * street addresses, GPS coordinates, ratings, or restaurant partnerships are
 * fabricated.
 */

const IST_TIMEZONE = "Asia/Kolkata";

export const DEMO_CAMPUS_LOCATIONS = {
  campus_main_01: "BiteSync Demo Campus · Chennai",
};

export const DEMO_RESTAURANT_META = {
  rest_sim_01: {
    description:
      "Illustrative campus kitchen serving dum biryanis, tiffin staples, and crispy starters.",
    locationLabel: "Demo Food Court · Block A (illustrative)",
    hours: { open: "09:00", close: "22:30", timezone: IST_TIMEZONE },
  },
  rest_sim_02: {
    description:
      "Illustrative canteen focused on rice bowls, fresh salads, and North Indian lunches.",
    locationLabel: "Demo Canteen Wing · Block B (illustrative)",
    hours: { open: "08:30", close: "21:00", timezone: IST_TIMEZONE },
  },
  rest_sim_03: {
    description:
      "Illustrative evening pizzeria with hand-tossed pizzas, garlic bread, and group sides.",
    locationLabel: "Demo Hostel Plaza · North Wing (illustrative)",
    hours: { open: "16:00", close: "02:00", timezone: IST_TIMEZONE },
  },
  rest_sim_04: {
    description:
      "Illustrative quick-bite stall offering masala chai, cold coffee, and stuffed kathi rolls.",
    locationLabel: "Demo Gate Kiosk · Main Lawn (illustrative)",
    hours: { open: "07:00", close: "23:00", timezone: IST_TIMEZONE },
  },
};

const DEFAULT_DEMO_HOURS = {
  open: "09:00",
  close: "22:00",
  timezone: IST_TIMEZONE,
};

export const DEMO_ITEM_DESCRIPTIONS = {
  sim_item_0101:
    "Aromatic basmati rice slow-cooked with seasonal vegetables and whole spices.",
  sim_item_0102:
    "Spiced chicken layered with saffron-tinted dum rice and traditional masala.",
  sim_item_0103:
    "Crispy fried paneer cubes tossed in curry leaves, garlic, and green chillies.",
  sim_item_0104:
    "Wok-tossed basmati rice with scrambled egg, spring onion, and mild pepper.",
  sim_item_0105:
    "Golden fermented rice-lentil crepe folded around mildly spiced potato masala.",
  sim_item_0201:
    "Slow-simmered red kidney bean curry served over warm steamed rice.",
  sim_item_0202:
    "Herb-grilled chicken slices paired with seasoned rice and sautéed veggies.",
  sim_item_0203:
    "Tangy chickpea curry served with soft tandoori-style kulche for lunch.",
  sim_item_0204:
    "Chilled quinoa tossed with paneer cubes, crisp greens, and light dressing.",
  sim_item_0301:
    "Classic hand-tossed crust topped with tomato sauce, mozzarella, and herbs.",
  sim_item_0302:
    "Oven-baked pizza topped with melted cheese and savoury pepperoni slices.",
  sim_item_0303:
    "Hand-tossed vegetarian pizza loaded with bell peppers, onions, and mushrooms.",
  sim_item_0304:
    "Warm garlic-butter bread baked with mozzarella and sprinkled with oregano.",
  sim_item_0305:
    "Crispy oven-roasted chicken wings coated in zesty peri-peri seasoning.",
  sim_item_0401:
    "Char-grilled paneer tikka wrapped in a flaky flatbread with mint chutney.",
  sim_item_0402:
    "Flaky egg-layered flatbread rolled with spiced chicken and crunchy onions.",
  sim_item_0403:
    "Freshly brewed Assam tea simmered with milk, cardamom, and crushed ginger.",
  sim_item_0404:
    "Chilled whipped coffee blended smooth with milk and a light cocoa dusting.",
};

function parseTimeToMinutes(hhmm) {
  const match = /^(\d{2}):(\d{2})$/.exec(String(hhmm || ""));
  if (!match) return null;
  const h = Number(match[1]);
  const m = Number(match[2]);
  if (h < 0 || h > 23 || m < 0 || m > 59) return null;
  return h * 60 + m;
}

export function formatTime12h(hhmm) {
  const mins = parseTimeToMinutes(hhmm);
  if (mins === null) return "";
  const h24 = Math.floor(mins / 60);
  const m = mins % 60;
  const suffix = h24 >= 12 ? "PM" : "AM";
  const h12 = h24 % 12 === 0 ? 12 : h24 % 12;
  return `${h12}:${String(m).padStart(2, "0")} ${suffix}`;
}

export function getMinutesInTimezone(date = new Date(), timeZone = IST_TIMEZONE) {
  const parts = new Intl.DateTimeFormat("en-US", {
    timeZone,
    hour12: false,
    hour: "2-digit",
    minute: "2-digit",
  }).formatToParts(date);
  const hourRaw = Number(parts.find((p) => p.type === "hour")?.value ?? 0);
  const minute = Number(parts.find((p) => p.type === "minute")?.value ?? 0);
  const hour = hourRaw === 24 ? 0 : hourRaw;
  return hour * 60 + minute;
}

/**
 * Evaluate operating hours in Asia/Kolkata, including midnight-crossing windows
 * such as 16:00 -> 02:00.
 */
export function getOperatingStatus(hours = DEFAULT_DEMO_HOURS, now = new Date()) {
  const tz = hours?.timezone || IST_TIMEZONE;
  const openMin = parseTimeToMinutes(hours?.open);
  const closeMin = parseTimeToMinutes(hours?.close);
  if (openMin === null || closeMin === null) {
    return {
      isOpen: false,
      label: "Hours unavailable",
      detail: "",
      rangeLabel: "Hours unavailable",
      timezone: "IST",
    };
  }

  const openLabel = formatTime12h(hours.open);
  const closeLabel = formatTime12h(hours.close);
  const rangeLabel = `${openLabel} – ${closeLabel}`;

  if (openMin === closeMin) {
    return {
      isOpen: true,
      label: "Open Now",
      detail: "Open 24 hours",
      rangeLabel: "Open 24 hours",
      timezone: "IST",
    };
  }

  const nowMin = getMinutesInTimezone(now, tz);
  const isOpen =
    openMin < closeMin
      ? nowMin >= openMin && nowMin < closeMin
      : nowMin >= openMin || nowMin < closeMin;

  return {
    isOpen,
    label: isOpen ? "Open Now" : "Closed",
    detail: isOpen ? `Closes at ${closeLabel}` : `Opens at ${openLabel}`,
    rangeLabel,
    timezone: "IST",
  };
}

export function getRestaurantMeta(restaurant, activeCampus, now = new Date()) {
  const preset = DEMO_RESTAURANT_META[restaurant?.id] || null;
  const hours = restaurant?.hours || preset?.hours || DEFAULT_DEMO_HOURS;
  const op = getOperatingStatus(hours, now);
  const backendOpen = restaurant?.isAvailable !== false;
  const campusLabel = activeCampus
    ? activeCampus.city
      ? `${activeCampus.name} · ${activeCampus.city}`
      : activeCampus.name
    : DEMO_CAMPUS_LOCATIONS[restaurant?.campus_id] || "";
  const description =
    restaurant?.description ||
    preset?.description ||
    (restaurant?.cuisines?.length
      ? `Demo campus dining featuring ${restaurant.cuisines.join(", ").toLowerCase()}.`
      : "Illustrative demo campus dining option.");
  const locationLabel =
    restaurant?.locationLabel ||
    preset?.locationLabel ||
    (campusLabel ? `${campusLabel} (illustrative)` : "Demo campus location (illustrative)");

  const effectiveOpen = backendOpen && op.isOpen;
  return {
    description,
    locationLabel,
    campusLabel,
    hours,
    openLabel: formatTime12h(hours.open),
    closeLabel: formatTime12h(hours.close),
    hoursRange: op.rangeLabel,
    timezone: op.timezone,
    isOpen: effectiveOpen,
    statusLabel: !backendOpen ? "Closed" : op.label,
    statusDetail: !backendOpen ? "Currently unavailable" : op.detail,
    isIllustrativeHours: true,
  };
}

export function getItemDescription(item) {
  return (
    item?.description ||
    DEMO_ITEM_DESCRIPTIONS[item?.id] ||
    DEMO_ITEM_DESCRIPTIONS[item?.swiggy_item_id] ||
    (item?.category
      ? `Illustrative ${item.category.toLowerCase()} item from the simulated campus menu.`
      : "Illustrative item from the simulated campus menu.")
  );
}
