import { seeds, transition, valid } from "./catalog";
import { analyze, synthetic, completed, unique } from "./analysis";
import { revalidate } from "./matcher";
export {
  smartComboApi,
  fromBackendCombo,
  fromBackendPattern,
  fromBackendSuggestions,
  fromBackendComboSavings,
  getPartnerKey,
  setPartnerKey,
  clearPartnerKey,
  normalizeSmartComboError,
  toApiMealPeriod,
  fromApiMealPeriod,
  fromApiStatus,
  toApiStatus,
} from "./apiAdapter";
// Local adapter preserved for mock mode (VITE_USE_MOCK=true); live mode uses smartComboApi (v0.7.0).
export const intelligence = {
  history(data) {
    return unique([
      ...synthetic,
      ...completed(data.groups || {}).filter(
        (o) => o.date > (data.comboReset || 0),
      ),
    ]);
  },
  patterns: analyze,
  offers(data) {
    return [
      ...seeds.filter((s) => !data.offers?.[s.id]),
      ...Object.values(data.offers || {}),
    ];
  },
  review(data, c, status) {
    const all = this.offers(data),
      prior = all.find((o) => o.id === c.id);
    if (prior && prior.status !== c.status)
      throw Error("This offer has changed. Reopen it.");
    if (!valid(c))
      throw Error("Enter a valid offer below the original menu total.");
    const offer = status === c.status ? c : transition(c, status, all);
    const offers = { ...data.offers, [offer.id]: offer };
    const active = this.offers({ offers });
    const groups = Object.fromEntries(
      Object.entries(data.groups || {}).map(([key, g]) => [
        key,
        revalidate(g, active),
      ]),
    );
    return { ...data, groups, offers };
  },
  reset(data) {
    const groups = Object.fromEntries(
      Object.entries(data.groups || {}).map(([key, g]) => [
        key,
        revalidate(g, []),
      ]),
    );
    return { ...data, offers: {}, groups, comboReset: Date.now() };
  },
};
