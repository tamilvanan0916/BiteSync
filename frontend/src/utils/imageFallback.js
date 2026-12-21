/**
 * Generates a clean inline SVG fallback data URI for food/restaurant images
 * so broken external URLs never show a broken image icon.
 */
export function getFoodFallbackSvg(label = "BITESYNC") {
  const safeLabel = String(label)
    .slice(0, 24)
    .replace(/[<>&"']/g, "");
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="600" height="400" viewBox="0 0 600 400">
    <defs>
      <linearGradient id="g" x1="0" y1="0" x2="1" y2="1">
        <stop offset="0%" stop-color="#FFF0E3"/>
        <stop offset="100%" stop-color="#FFE0C7"/>
      </linearGradient>
    </defs>
    <rect width="600" height="400" fill="url(#g)"/>
    <circle cx="300" cy="175" r="56" fill="#FC8019" opacity="0.18"/>
    <circle cx="300" cy="175" r="36" fill="#FC8019" opacity="0.28"/>
    <text x="300" y="185" text-anchor="middle" font-family="Inter, sans-serif" font-size="32" font-weight="700" fill="#E85D04">🍽️</text>
    <text x="300" y="265" text-anchor="middle" font-family="Inter, sans-serif" font-size="18" font-weight="700" fill="#222222">${safeLabel}</text>
    <text x="300" y="290" text-anchor="middle" font-family="Inter, sans-serif" font-size="13" fill="#6B7280">BITESYNC Campus Dining</text>
  </svg>`;
  return `data:image/svg+xml;charset=UTF-8,${encodeURIComponent(svg)}`;
}

export function handleImageError(e, label) {
  if (e?.currentTarget && !e.currentTarget.dataset.fallbackApplied) {
    e.currentTarget.dataset.fallbackApplied = "true";
    e.currentTarget.src = getFoodFallbackSvg(label);
  }
}

const photos = {
  rest_sim_01: "rest_1",
  rest_sim_02: "rest_3",
  rest_sim_03: "rest_2",
  rest_sim_04: "item_304",
  sim_item_0101: "item_102",
  sim_item_0102: "item_101",
  sim_item_0103: "item_102",
  sim_item_0104: "item_501",
  sim_item_0105: "item_301",
  sim_item_0201: "item_701",
  sim_item_0202: "item_501",
  sim_item_0203: "item_104",
  sim_item_0204: "rest_3",
  sim_item_0301: "item_201",
  sim_item_0302: "item_202",
  sim_item_0303: "rest_2",
  sim_item_0304: "item_203",
  sim_item_0305: "item_103",
  sim_item_0401: "item_104",
  sim_item_0402: "rest_3",
  sim_item_0403: "item_304",
  sim_item_0404: "item_603",
};
export const catalogPhoto = (id) =>
  photos[id] ? "/" + photos[id] + ".jpg" : getFoodFallbackSvg("BITESYNC");
