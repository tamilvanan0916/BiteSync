/**
 * Generates a clean inline SVG fallback data URI for food/restaurant images
 * so broken external URLs never show a broken image icon.
 */
export function getFoodFallbackSvg(label = "BITESYNC", subtitle = "Simulated Demo Menu") {
  const safeLabel = String(label)
    .slice(0, 26)
    .replace(/[<>&"']/g, "");
  const safeSub = String(subtitle)
    .slice(0, 32)
    .replace(/[<>&"']/g, "");
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="600" height="400" viewBox="0 0 600 400">
    <defs>
      <linearGradient id="g" x1="0" y1="0" x2="1" y2="1">
        <stop offset="0%" stop-color="#FFF2E6"/>
        <stop offset="100%" stop-color="#FFDCC0"/>
      </linearGradient>
    </defs>
    <rect width="600" height="400" fill="url(#g)"/>
    <circle cx="300" cy="164" r="64" fill="#FC8019" opacity="0.16"/>
    <circle cx="300" cy="164" r="46" fill="#FFFFFF" opacity="0.92"/>
    <path d="M278 170h44M284 158c0-9 7-16 16-16s16 7 16 16v4h-32v-4zM300 138v4" stroke="#BF4600" stroke-width="4" stroke-linecap="round" fill="none"/>
    <text x="300" y="268" text-anchor="middle" font-family="Inter, Arial, sans-serif" font-size="24" font-weight="700" fill="#29221D">${safeLabel}</text>
    <text x="300" y="298" text-anchor="middle" font-family="Inter, Arial, sans-serif" font-size="14" font-weight="600" fill="#884015">${safeSub}</text>
  </svg>`;
  return `data:image/svg+xml;charset=UTF-8,${encodeURIComponent(svg)}`;
}

export function handleImageError(e, label) {
  if (e?.currentTarget && !e.currentTarget.dataset.fallbackApplied) {
    e.currentTarget.dataset.fallbackApplied = "true";
    e.currentTarget.src = getFoodFallbackSvg(label);
  }
}

// Map simulated catalog IDs strictly to matching local photos; items without a
// matching dish photo fall back to crisp labelled SVG artwork (never unrelated photos).
const photos = {
  rest_sim_01: "rest_1",
  rest_sim_02: "rest_7",
  rest_sim_03: "rest_2",
  rest_sim_04: "item_304",
  sim_item_0101: "item_102",
  sim_item_0102: "item_101",
  sim_item_0103: "item_103",
  sim_item_0104: "item_501",
  sim_item_0105: "item_301",
  sim_item_0201: "item_701",
  sim_item_0202: "item_501",
  sim_item_0203: "item_104",
  sim_item_0301: "item_201",
  sim_item_0302: "item_202",
  sim_item_0303: "rest_2",
  sim_item_0304: "item_203",
  sim_item_0305: "item_103",
  sim_item_0403: "item_304",
  sim_item_0404: "item_603",
};
export const catalogPhoto = (id, label, category) =>
  photos[id]
    ? "/" + photos[id] + ".jpg"
    : getFoodFallbackSvg(label || "BITESYNC", category || "Simulated Demo Menu");
