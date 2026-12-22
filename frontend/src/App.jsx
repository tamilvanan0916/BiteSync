import { Cart, Tracking, History, Analytics } from "./Checkout";
import { useRef, useState, useEffect, createContext, useContext } from "react";
import {
  Link,
  NavLink,
  useNavigate,
  useLocation,
  Routes,
  Route,
} from "react-router-dom";
import {
  ShoppingBag,
  MapPin,
  Users,
  ArrowRight,
  ChefHat,
  Search,
  Star,
  Clock,
  Copy,
  CheckCircle2,
  Plus,
  Minus,
  TicketPercent,
} from "lucide-react";
import {
  CAMPUSES,
  COLLECTION_POINTS,
  MOCK_RESTAURANTS,
  FOOD_CATEGORIES,
  MOCK_COUPONS,
} from "./data/mockData";
import { ComboRoutes, ModeBar } from "./combos/Portal";
import { intelligence } from "./combos/service";
import { revalidate } from "./combos/matcher";
import { IS_MOCK_MODE as configuredMock } from "./services/api";
import { TRACKING_STAGES } from "./services/mockService";
import * as server from "./services/backend";
import { create, join, bill, change } from "./services/orders";
import { formatPaise as money } from "./utils/currency";
import { catalogPhoto, handleImageError } from "./utils/imageFallback";
import { getRestaurantMeta, getItemDescription } from "./utils/demoCatalogMeta";

const Context = createContext(null),
  useShop = () => useContext(Context);
const key = configuredMock ? "bs-campus-v2" : "bs-combo-sandbox-v1";
const read = () => JSON.parse(localStorage.getItem(key) || "{}");
const formatCampusLabel = (c) =>
  !c ? "" : c.city ? `${c.name} · ${c.city}` : c.name;
const Action = ({ to, children, light }) => (
  <Link className={"btn " + (light ? "light" : "")} to={to}>
    {children}
  </Link>
);
function Photo({ item, className }) {
  const { mock } = useShop();
  return (
    <img
      className={className}
      alt={item.name}
      src={
        mock
          ? "/" + item.id + ".jpg"
          : catalogPhoto(item.id, item.name, item.category)
      }
      onError={(e) => handleImageError(e, item.name || "Food")}
    />
  );
}
export default function App() {
  return <Workspace key={String(configuredMock)} mock={configuredMock} />;
}
function Workspace({ mock }) {
  const [data, set] = useState(() => (mock ? read() : {})),
    [catalog, load] = useState(
      mock
        ? {
            campuses: CAMPUSES.map((id) => ({ id, name: id })),
            rows: MOCK_RESTAURANTS,
          }
        : null,
    );
  const [error, fail] = useState(""),
    [toast, say] = useState(""),
    [busy, wait] = useState(false);
  const nav = useNavigate(),
    { pathname } = useLocation();
  const groups = data.groups || {},
    g = groups[data.current],
    history = Object.values(groups)
      .filter((x) => x.closed && x.date)
      .sort((a, b) => b.date - a.date);
  const activeCampus =
      catalog?.campuses.find((x) => x.id === data.campus) ||
      catalog?.campuses[0] ||
      null,
    campus = activeCampus?.id || "",
    rows =
      catalog?.rows.filter((r) => mock || (campus && r.campus_id === campus)) ||
      [],
    r = rows.find((x) => x.id === g?.rid);
  useEffect(() => {
    if (!mock) return;
    function sync(e) {
      if (e.key === key && e.newValue) set(read());
    }
    window.addEventListener("storage", sync);
    return () => window.removeEventListener("storage", sync);
  }, [mock]);
  function save(next) {
    if (mock) localStorage.setItem(key, JSON.stringify(next));
    set(next);
  }
  function update(next) {
    setSyncError("");
    if (mock) next = revalidate(next, intelligence.offers(data));
    const id = mock ? next.code : next.group_id;
    save({
      ...data,
      current: id,
      campus: next.campus,
      groups: { ...groups, [id]: next },
    });
  }

  const [syncError, setSyncError] = useState("");
  const [connected, connect] = useState(null),
    [recovery, recover] = useState(false);
  const polling = useRef(null),
    writing = useRef(false);
  function clearGroup() {
    polling.current?.abort();
    server.forget();
    set({ campus });
  }
  function report(e) {
    if (e.offline) connect(false);
    if (e.expired) {
      clearGroup();
      recover(true);
    }
    fail(String(e.message));
  }
  async function bootstrap() {
    const list = await server.catalog();
    const saved = server.restore();
    if (saved) {
      try {
        update(await server.refresh(saved));
      } catch (e) {
        if (!e.expired) throw e;
        report(e);
      }
    }
    load(list);
    connect(true);
  }
  async function synchronize() {
    if (writing.current || polling.current || !g || g.closed) return;
    const controller = new AbortController();
    polling.current = controller;
    try {
      const next = await server.refresh(g, controller.signal);
      if (!controller.signal.aborted) {
        update(next);
        setSyncError("");
        connect(true);
      }
    } catch (e) {
      if (!controller.signal.aborted) {
        if (e.expired) report(e);
        else {
          if (e.offline) connect(false);
          setSyncError(
            "Cart update failed. Showing the last saved bill. Retrying automatically.",
          );
        }
      }
    } finally {
      if (polling.current === controller) polling.current = null;
    }
  }
  useEffect(() => {
    if (mock || !g || g.closed) return;
    const timer = setInterval(synchronize, 5000);
    return () => {
      clearInterval(timer);
      polling.current?.abort();
      polling.current = null;
    };
  }, [g?.group_id, g?.closed]);
  useEffect(() => {
    if (mock) return;
    let active = true;
    async function check() {
      let ok = false;
      try {
        ok = await server.healthy();
      } catch {}
      if (active) connect(ok);
    }
    check();
    const timer = setInterval(check, 10000);
    return () => {
      active = false;
      clearInterval(timer);
    };
  }, []);
  async function leave() {
    await server.request(
      "groups/" + g.group_id + "/leave",
      undefined,
      g.member_token,
      "POST",
    );
    clearGroup();
    nav("/dashboard");
    say("Left the group");
  }
  async function run(fn) {
    if (!mock && writing.current) return;
    writing.current = true;
    polling.current?.abort();

    fail("");
    wait(true);
    try {
      const task = fn();
      if (task?.then) await task;
    } catch (e) {
      report(e);
    } finally {
      writing.current = false;
      wait(false);
    }
  }
  useEffect(() => {
    if (!mock) run(bootstrap);
  }, []);
  useEffect(() => {
    if (catalog) {
      fail("");
      recover(false);
    }
    window.scrollTo(0, 0);
  }, [pathname]);
  useEffect(() => {
    const t = setTimeout(() => say(""), 2400);
    return () => clearTimeout(t);
  }, [toast]);
  async function mutate(path, body, method) {
    await server.request(
      "groups/" + g.group_id + "/" + path,
      body,
      g.member_token,
      method,
    );
    update(await server.refresh(g));
  }
  const b = g && (mock ? bill(g) : g.bill);
  return (
    <Context.Provider
      value={{
        data,
        mock,
        save,
        catalog,
        rows,
        g,
        r,
        b,
        history,
        campus,
        activeCampus,
        groups,
        update,
        run,
        mutate,
        leave,
        reloadCatalog: () => run(bootstrap),
        nav,
        say,
      }}
    >
      <header>
        <nav>
          <Link className="logo" to="/">
            <ChefHat />
            BITESYNC
          </Link>
          <div className="links">
            {[
              ["dashboard", "Dashboard"],
              ["food", "Explore"],
              ["analytics", "Savings"],
              ["smart-combos", "Smart Combos"],
            ].map(([path, name]) => (
              <NavLink key={path} to={"/" + path}>
                {name}
              </NavLink>
            ))}
          </div>
          <Action to="/cart">
            <ShoppingBag size={18} />
            Cart ·{" "}
            {g && !g.closed ? g.items.reduce((n, i) => n + i.quantity, 0) : 0}
          </Action>
        </nav>
      </header>
      <main aria-busy={busy}>
        <ModeBar sandbox={mock && !configuredMock} live={!mock} />
        <div className="row meta">
          <span className="campus-chip">
            <MapPin size={16} aria-hidden="true" />
            {activeCampus
              ? formatCampusLabel(activeCampus)
              : !catalog
                ? "Loading campus…"
                : "No campus available"}
          </span>
          <small>
            <span className={connected ? "source online" : "source"}>
              {mock
                ? "Local mock mode"
                : connected === null
                  ? "Checking backend"
                  : connected
                    ? "Backend connected"
                    : "Backend unavailable"}{" "}
              · Simulated restaurant catalog
            </span>
            Illustrative savings · No live Swiggy connection
          </small>
        </div>
        {syncError && g && !g.closed && <p role="status">{syncError}</p>}
        {recovery && (
          <section>
            Membership expired.{" "}
            <button
              onClick={() => {
                recover(false);
                fail("");
                nav("/join");
              }}
            >
              Join again
            </button>{" "}
            <button
              className="light"
              onClick={() => {
                recover(false);
                fail("");
                nav("/create");
              }}
            >
              Start another group
            </button>
          </section>
        )}
        {error && (
          <div role="alert">
            {error}{" "}
            {catalog && <button onClick={() => fail("")}>Dismiss</button>}
          </div>
        )}
        {busy && <div className="progress" />}
        {toast && (
          <aside className="toast" role="status">
            {toast}
          </aside>
        )}
        {!catalog ? (
          error ? (
            <button onClick={() => run(bootstrap)}>Retry backend</button>
          ) : (
            <div className="skeleton" />
          )
        ) : (
          <Routes>
            <Route path="/smart-combos" element={<ComboRoutes />} />
            <Route path="/combo-details/:id" element={<ComboRoutes />} />
            <Route path="/partner/*" element={<ComboRoutes />} />
            <Route path="/" element={<Home />} />
            <Route path="/dashboard" element={<Home dashboard />} />
            <Route path="/food" element={<Explore />} />
            <Route path="/menu/:id" element={<Menu key={pathname} />} />
            <Route path="/create" element={<GroupForm key="create" />} />
            <Route path="/join" element={<GroupForm joining key="join" />} />
            {["cart", "split", "review", "tracking"].map((page) => (
              <Route
                key={page}
                path={"/" + page}
                element={
                  !g ? (
                    <Empty />
                  ) : g.closed ? (
                    <Tracking />
                  ) : (
                    <Cart page={page} />
                  )
                }
              />
            ))}
            <Route path="/analytics" element={<Analytics />} />
            <Route path="*" element={<Empty />} />
          </Routes>
        )}
      </main>
      <footer>
        TEAM SPARKS &nbsp; / &nbsp; BITESYNC · No real orders or payments
      </footer>
    </Context.Provider>
  );
}
function Empty() {
  return (
    <section>
      <h1>Start a group order</h1>
      <p>Create a cart or join your friends with a code.</p>
      <Actions />
    </section>
  );
}
function Actions() {
  return (
    <div className="wrap">
      <Action to="/create">
        <Users size={18} />
        Create Group
      </Action>
      <Action light to="/join">
        Join Group
      </Action>
    </div>
  );
}
function Campus() {
  const { catalog, campus, data, save, g } = useShop();
  const hasCampuses = catalog.campuses.length > 0;
  return (
    <select
      aria-label="Campus"
      disabled={(g && !g.closed) || !hasCampuses}
      value={hasCampuses ? campus : ""}
      onChange={(e) => save({ ...data, campus: e.target.value })}
    >
      {hasCampuses ? (
        catalog.campuses.map((c) => (
          <option key={c.id} value={c.id}>
            {formatCampusLabel(c)}
          </option>
        ))
      ) : (
        <option value="">No campuses available</option>
      )}
    </select>
  );
}
function Home({ dashboard }) {
  const { mock, activeCampus, g, b, history, rows } = useShop();
  return (
    <>
      {dashboard ? (
        <>
          <div className="row dashboard-head">
            <div>
              <h1>
                Welcome,{" "}
                {g?.members.find((m) => m.id === g.active)?.name || "foodie"}!
              </h1>
              <p className="dashboard-subtitle">
                <MapPin size={15} aria-hidden="true" />
                {activeCampus
                  ? formatCampusLabel(activeCampus)
                  : "No campus selected · Simulated catalog"}
              </p>
            </div>
            <Actions />
          </div>
          {g ? (
            <section className="status-card">
              <h2>
                {g.name} ·{" "}
                {g.closed
                  ? mock
                    ? "Confirmed"
                    : "Finalized"
                  : g.items.length + " cart lines"}
              </h2>
              <Link to="/cart">
                {money(
                  !mock && g.comboSavings?.combo_applied
                    ? g.comboSavings.final_group_total_paise
                    : b.finalGroupTotalPaise,
                )}{" "}
                total ·{" "}
                {money(
                  !mock && g.comboSavings?.combo_applied
                    ? g.comboSavings.total_estimated_savings_paise
                    : b.savings.estimatedTotalSavingsPaise,
                )}{" "}
                estimated savings →
              </Link>
            </section>
          ) : (
            <section className="status-card">
              <h2>No active group</h2>
              <p>
                Create a group cart or join friends with an 8-character code to
                split delivery and apply Smart Combos.
              </p>
            </section>
          )}
          <Explore />
          <h2>Recent orders</h2>
          {history.length ? (
            <History list={history.slice(0, 3)} />
          ) : (
            <section className="status-card">
              <p>
                {mock
                  ? "No completed checkouts yet."
                  : "Order history is unavailable in backend mode."}
              </p>
            </section>
          )}
        </>
      ) : (
        <>
          <div className="hero">
            <div>
              <strong>THE CAMPUS FOOD CLUB</strong>
              <h1>
                Order Together.
                <br />
                <em>Save Together.</em>
              </h1>
              <p>
                Bring your friends to one cart. Pick your own dishes, share
                delivery and see exactly who owes what.
              </p>
              <Campus />
              <div className="wrap">
                <Action to="/food">
                  Explore Food <ArrowRight size={18} />
                </Action>
                <Action light to="/create">
                  Create Group
                </Action>
                <Link to="/join">Join Group</Link>
              </div>
            </div>
            <div className="heroPic">
              <img src="/rest_2.jpg" alt="Fresh pizza to share" />
              <b>
                <Users /> One cart · Up to 10 friends
              </b>
            </div>
          </div>
          <div className="row">
            <h2>Campus favourites</h2>
            <Link to="/food">View all →</Link>
          </div>
          {rows.length ? (
            <div className="grid">
              {rows.slice(0, 3).map((x) => (
                <Card key={x.id} x={x} />
              ))}
            </div>
          ) : (
            <section className="empty-state">
              <h3>No simulated restaurants available</h3>
              <p>
                {mock
                  ? "No restaurants are available for the selected campus."
                  : "The backend returned an empty SIMULATED_CATALOG. Seed the catalog with python -m app.cli --seed and retry."}
              </p>
            </section>
          )}
        </>
      )}
    </>
  );
}
function Card({ x }) {
  const { mock, activeCampus } = useShop();
  const meta = getRestaurantMeta(x, activeCampus);
  return (
    <Link className="card restaurant-card" to={"/menu/" + x.id}>
      <div className="card-media">
        <Photo item={x} />
        <span
          className={"status-pill " + (meta.isOpen ? "is-open" : "is-closed")}
        >
          {meta.statusLabel}
        </span>
      </div>
      <div className="card-body">
        <div className="row card-title-row">
          <b>{x.name}</b>
          {x.rating && (
            <small className="rating">
              <Star size={13} fill="currentColor" aria-hidden="true" />
              {x.rating}
            </small>
          )}
        </div>
        <p className="card-desc">{meta.description}</p>
        <p className="card-cuisine">{x.cuisines.join(" · ")}</p>
        <div className="card-meta-list">
          <span>
            <MapPin size={14} aria-hidden="true" />
            {meta.locationLabel}
          </span>
          {meta.campusLabel && (
            <small className="card-campus">{meta.campusLabel}</small>
          )}
          <span>
            <Clock size={14} aria-hidden="true" />
            {meta.hoursRange} {meta.timezone} · {meta.statusDetail}
            {x.deliveryTimeMins ? ` · ${x.deliveryTimeMins} min` : ""}
          </span>
          <small className="demo-hours-note">
            Demo hours ({meta.timezone}){mock && x.priceForTwoPaise ? " · " + money(x.priceForTwoPaise) + " for two" : ""}
          </small>
        </div>
        {x.offerBadge && (
          <strong>
            <TicketPercent size={16} aria-hidden="true" />
            {x.offerBadge}
          </strong>
        )}
        <div className="card-cta">
          <span className="view-menu-btn">
            View Menu <ArrowRight size={15} aria-hidden="true" />
          </span>
        </div>
      </div>
    </Link>
  );
}
export function filter(rows, q, cat, flags, sort) {
  return rows
    .filter(
      (x) =>
        [x.name, ...x.cuisines, ...(x.menu || []).map((i) => i.name)]
          .join(" ")
          .toLowerCase()
          .includes(q.trim().toLowerCase()) &&
        (!cat ||
          x.cuisines.includes(cat) ||
          x.menu?.some((i) => i.category === cat)) &&
        (!flags.Veg || x.isVegOnly) &&
        (!flags.Budget || x.priceForTwoPaise <= 35000) &&
        (!flags.Offers || x.hasOffer),
    )
    .sort((a, b) =>
      sort === "rating" ? b.rating - a.rating : a[sort] - b[sort],
    );
}
function Explore() {
  const { mock, rows, campus, reloadCatalog } = useShop(),
    [q, Q] = useState(""),
    [cat, C] = useState(""),
    [flags, F] = useState({}),
    [sort, S] = useState(mock ? "rating" : "deliveryTimeMins");

  const query = mock ? "" : q.trim();
  const hasFilters = Boolean(
    q.trim() || cat || Object.values(flags).some(Boolean),
  );
  const [results, show] = useState(null);
  useEffect(() => {
    show(null);
    if (!query) return;
    const controller = new AbortController();
    const timer = setTimeout(async () => {
      try {
        const matches = await server.searchRestaurants(
          query,
          campus,
          controller.signal,
        );
        if (!controller.signal.aborted) show({ matches });
      } catch (e) {
        if (!controller.signal.aborted) show({ error: e.message });
      }
    }, 350);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [query, campus]);
  const categories = mock
    ? FOOD_CATEGORIES.map((c) => c.label)
    : ["All", ...new Set(rows.flatMap((r) => r.cuisines).filter(Boolean))];
  const found = filter(
    query ? results?.matches || [] : rows,
    mock ? q : "",
    cat,
    flags,
    sort,
  );
  function clearFilters() {
    Q("");
    C("");
    F({});
  }

  return (
    <>
      <h2>Find your next bite</h2>
      <label className="search">
        <Search size={18} aria-hidden="true" />
        <input
          maxLength={100}
          placeholder={
            mock
              ? "Search restaurants, cuisine, or dishes"
              : "Search restaurants or cuisine"
          }
          value={q}
          onChange={(e) => Q(e.target.value)}
        />
      </label>
      <div className="wrap">
        {categories.map((c) => (
          <button
            key={c}
            type="button"
            className={(cat || "All") === c ? "" : "light"}
            onClick={() => C(c === "All" ? "" : c)}
          >
            {c}
          </button>
        ))}
      </div>
      <div className="wrap">
        {mock &&
          ["Veg", "Budget", "Offers"].map((k) => (
            <label key={k} className="check-label">
              <input
                type="checkbox"
                checked={!!flags[k]}
                onChange={() => F({ ...flags, [k]: !flags[k] })}
              />
              {k === "Budget" ? "≤ ₹350 for two" : k}
            </label>
          ))}
        <select
          aria-label="Sort"
          value={sort}
          onChange={(e) => S(e.target.value)}
        >
          {mock && <option value="rating">Top rated</option>}
          <option value="deliveryTimeMins">Fastest</option>
          {mock && <option value="priceForTwoPaise">Lowest price</option>}
        </select>
      </div>
      {found.length > 0 && (
        <div className="grid">
          {found.map((x) => (
            <Card key={x.id} x={x} />
          ))}
        </div>
      )}
      {query && !results ? (
        <section className="empty-state" role="status">
          <p>Searching restaurants…</p>
        </section>
      ) : results?.error ? (
        <section className="empty-state" role="alert">
          <p>{results.error}</p>
        </section>
      ) : (
        !found.length &&
        (!hasFilters && rows.length === 0 ? (
          <section className="empty-state">
            <h3>No simulated restaurants available</h3>
            <p>
              {mock
                ? "No restaurants are available for the selected campus."
                : "The backend returned an empty SIMULATED_CATALOG. Seed the catalog with python -m app.cli --seed and retry."}
            </p>
            {!mock && (
              <button type="button" onClick={reloadCatalog}>
                Retry catalog
              </button>
            )}
          </section>
        ) : (
          <section className="empty-state">
            <p>No matches. Try another cuisine or clear a filter.</p>
            {hasFilters && (
              <button type="button" className="light" onClick={clearFilters}>
                Clear filters
              </button>
            )}
          </section>
        ))
      )}
    </>
  );
}
function GroupForm({ joining }) {
  const {
    mock,
    catalog,
    data,
    save,
    rows,
    groups,
    update,
    campus,
    nav,
    run,
    g,
  } = useShop();
  const { search } = useLocation();
  const [code, set] = useState("");
  const preview = mock ? groups[code] : undefined;
  const selected = new URLSearchParams(search).get("r");
  const available = rows.filter((x) => x.isAvailable);
  const [rid, setRid] = useState(
    () =>
      (selected && available.some((x) => x.id === selected)
        ? selected
        : available[0]?.id) || "",
  );
  useEffect(() => {
    if (joining || mock || !selected || (g && !g.closed)) return;
    const match = catalog?.rows.find((x) => x.id === selected);
    if (match?.campus_id && match.campus_id !== campus) {
      save({ ...data, campus: match.campus_id });
    }
  }, [joining, mock, selected]);
  useEffect(() => {
    if (joining) return;
    setRid((current) => {
      if (current && available.some((x) => x.id === current)) return current;
      if (selected && available.some((x) => x.id === selected)) return selected;
      return available[0]?.id || "";
    });
  }, [joining, campus, selected, catalog, rows.length]);
  function submit(e) {
    e.preventDefault();
    const f = Object.fromEntries(new FormData(e.target));
    run(async () => {
      const name = f.host.trim();
      if (!name || (!joining && !f.name.trim())) throw Error("Enter a name");
      if (!joining && (!campus || !available.some((x) => x.id === rid)))
        throw Error("Select an available campus and restaurant.");
      if (!mock && g && !g.closed)
        throw Error("Finish your current group first");
      if (mock)
        update(
          joining
            ? join(preview, name)
            : create({ ...f, rid, host: name, max: Number(f.max), campus }),
        );
      else {
        const session = await server.request(
          joining ? "groups/join" : "groups",
          joining
            ? { join_code: code, display_name: name }
            : {
                display_name: name,
                title: f.name.trim(),
                campus_id: campus,
                restaurant_id: rid,
                max_members: Number(f.max),
              },
        );
        server.remember({ ...session, point: f.point });
        update(await server.refresh({ ...session, point: f.point }));
      }
      nav("/cart");
    });
  }
  return (
    <form onSubmit={submit}>
      <h1>{joining ? "Join Group" : "Create Group"}</h1>
      <p>
        {mock
          ? "Demo codes work only in this browser profile on this device."
          : "FastAPI session · Simulated catalogue"}
      </p>
      {joining ? (
        <>
          <label>
            Invitation code
            <input
              required
              maxLength={32}
              value={code}
              onChange={(e) => set(e.target.value.trim().toUpperCase())}
            />
          </label>
          {preview && (
            <p>
              {preview.name} · {preview.members.length}/{preview.max} ·{" "}
              {MOCK_RESTAURANTS.find((x) => x.id === preview.rid)?.name} ·{" "}
              {preview.closed ? "Closed" : "Open"}
            </p>
          )}
        </>
      ) : (
        <>
          <label>
            Group name
            <input name="name" required maxLength={80} />
          </label>
          <label>
            Campus
            <Campus />
            {!catalog.campuses.length && (
              <small className="field-hint">
                No active campuses available. Seed the simulated catalog first.
              </small>
            )}
          </label>
          <label>
            Restaurant
            <select
              required
              name="rid"
              disabled={!available.length}
              value={available.length ? rid : ""}
              onChange={(e) => setRid(e.target.value)}
            >
              {available.length ? (
                available.map((r) => (
                  <option key={r.id} value={r.id}>
                    {r.name}
                  </option>
                ))
              ) : (
                <option value="">No restaurants available</option>
              )}
            </select>
            {!available.length && (
              <small className="field-hint">
                No open restaurants are available for the selected campus.
              </small>
            )}
            {(() => {
              const picked = available.find((x) => x.id === rid);
              if (!picked) return null;
              const pm = getRestaurantMeta(
                picked,
                catalog.campuses.find((c) => c.id === campus),
              );
              return (
                <small className="field-hint field-info">
                  {pm.locationLabel} · {picked.cuisines.join(" · ")} · Demo
                  hours: {pm.hoursRange} {pm.timezone} ({pm.statusLabel})
                </small>
              );
            })()}
          </label>
          <label>
            Collection point {!mock && "(host note only)"}
            <select name="point">
              {COLLECTION_POINTS.map((p) => (
                <option key={p}>{p}</option>
              ))}
            </select>
          </label>
          <label>
            Maximum members
            <input
              type="number"
              required
              min="1"
              max="10"
              defaultValue="10"
              name="max"
            />
          </label>
        </>
      )}
      <label>
        {joining ? "Student display name" : "Host name"}
        <input maxLength={40} name="host" required />
      </label>
      <button disabled={!joining && (!campus || !rid)}>
        {joining ? "Join" : "Create cart"}
      </button>
    </form>
  );
}
function Switch() {
  const { mock } = useShop();
  const { g, update } = useShop();
  return mock ? (
    <label>
      Ordering as{" "}
      <select
        value={g.active}
        onChange={(e) => update({ ...g, active: Number(e.target.value) })}
      >
        {g.members.map((m) => (
          <option key={m.id} value={m.id}>
            {m.name}
            {m.isHost ? " · Host" : ""}
          </option>
        ))}
      </select>
    </label>
  ) : (
    <p>{g.display_name}</p>
  );
}
function Qty({ item }) {
  const { mock } = useShop();
  const { g, run, update, mutate, say } = useShop();
  const line = g.items.find((i) => i.id === item.id && i.memberId === g.active);
  function edit(d) {
    run(() => {
      if (mock) update(change(g, g.rid, item, d));
      else if (d > 0)
        return mutate("items", { swiggy_item_id: item.id, quantity: 1 });
      else return mutate("items/" + line.line, undefined, "DELETE");
      say("Cart updated");
    });
  }
  return line ? (
    <span>
      <button aria-label="Remove" onClick={() => edit(-1)}>
        {mock ? <Minus size={15} /> : "Remove line"}
      </button>
      {line.quantity}
      <button aria-label="Increase" onClick={() => edit(1)}>
        <Plus size={15} />
      </button>
    </span>
  ) : (
    <button onClick={() => edit(1)}>Add +</button>
  );
}
function Menu() {
  const { mock, activeCampus, rows, g, b, run } = useShop(),
    id = useLocation().pathname.split("/").pop(),
    x = rows.find((r) => r.id === id);
  const [items, set] = useState(x?.menu),
    [veg, V] = useState(false),
    [dishQ, setDishQ] = useState(""),
    [dishCat, setDishCat] = useState(""),
    [failed, markFailed] = useState(false);
  function fetchMenu() {
    run(async () => {
      markFailed(false);
      try {
        set(await server.menu(id));
      } catch (e) {
        markFailed(true);
        throw e;
      }
    });
  }
  useEffect(() => {
    if (!mock && x) fetchMenu();
  }, [id]);
  if (!x) return <Empty />;
  if (!items)
    return (
      <section className="empty-state">
        {failed ? (
          <button onClick={fetchMenu}>Retry menu</button>
        ) : (
          <p role="status">Loading menu…</p>
        )}{" "}
        <Link to="/food">Back to restaurants</Link>
      </section>
    );
  const meta = getRestaurantMeta(x, activeCampus);
  const itemCategories = [
    "All",
    ...new Set(items.map((i) => i.category).filter(Boolean)),
  ];
  const active = g && !g.closed && g.rid === id,
    dishNeedle = dishQ.trim().toLowerCase(),
    shown = items?.filter(
      (i) =>
        (!veg || i.isVeg) &&
        (!dishCat || i.category === dishCat) &&
        (!dishNeedle ||
          `${i.name} ${i.category || ""} ${getItemDescription(i)}`
            .toLowerCase()
            .includes(dishNeedle)),
    );
  return (
    <>
      <Link to="/food">← Explore</Link>
      <section className="restaurant-banner">
        <div className="restaurant-cover">
          <Photo item={x} />
          <span
            className={"status-pill " + (meta.isOpen ? "is-open" : "is-closed")}
          >
            {meta.statusLabel}
          </span>
        </div>
        <div className="restaurant-info">
          <div className="row card-title-row">
            <h1>{x.name}</h1>
            {x.rating && (
              <small className="rating">
                <Star size={14} fill="currentColor" aria-hidden="true" />
                {x.rating}
              </small>
            )}
          </div>
          <p className="restaurant-desc">{meta.description}</p>
          <p className="card-cuisine">
            {x.cuisines.join(" · ")}
            {x.deliveryTimeMins ? ` · ~${x.deliveryTimeMins} min est.` : ""}
            {x.offerBadge ? " · " + x.offerBadge : ""}
          </p>
          <div className="restaurant-facts">
            <span>
              <MapPin size={15} aria-hidden="true" />
              {meta.campusLabel ? `${meta.campusLabel} · ` : ""}
              {meta.locationLabel}
            </span>
            <span>
              <Clock size={15} aria-hidden="true" />
              Opening Hours: {meta.hoursRange} {meta.timezone} (
              {meta.statusLabel}
              {meta.statusDetail ? ` · ${meta.statusDetail}` : ""})
            </span>
            <small className="demo-hours-note">
              Operating hours and campus locations are illustrative demo
              information ({meta.timezone}).
            </small>
          </div>
          <div className="wrap banner-actions">
            {!x.isAvailable ? (
              <strong>Restaurant currently unavailable</strong>
            ) : active ? (
              <>
                <Switch />
                <Action to="/cart">
                  Cart · {money(b.finalGroupTotalPaise)}
                </Action>
              </>
            ) : g && !g.closed ? (
              <p>
                Your cart belongs to another restaurant.{" "}
                <Link to="/cart">View group</Link>
              </p>
            ) : (
              <Action to={"/create?r=" + id}>Create Group to add items</Action>
            )}
          </div>
        </div>
      </section>
      <div className="menu-controls">
        <label className="search menu-search">
          <Search size={18} aria-hidden="true" />
          <input
            aria-label="Search dishes"
            maxLength={80}
            placeholder="Search dishes or category"
            value={dishQ}
            onChange={(e) => setDishQ(e.target.value)}
          />
        </label>
        <label className="check-label">
          <input type="checkbox" checked={veg} onChange={() => V(!veg)} />
          Vegetarian dishes
        </label>
      </div>
      {itemCategories.length > 1 && (
        <div className="wrap menu-cats">
          {itemCategories.map((c) => (
            <button
              key={c}
              type="button"
              className={(dishCat || "All") === c ? "" : "light"}
              onClick={() => setDishCat(c === "All" ? "" : c)}
            >
              {c}
            </button>
          ))}
        </div>
      )}
      {shown && !shown.length && (
        <section className="empty-state">
          <p>
            {items.length === 0
              ? "No dishes available."
              : "No dishes match your filter."}
          </p>
          {(veg || dishNeedle || dishCat) && (
            <button
              type="button"
              className="light"
              onClick={() => {
                V(false);
                setDishQ("");
                setDishCat("");
              }}
            >
              Clear filter
            </button>
          )}
        </section>
      )}
      {[...new Set(shown?.map((i) => i.category))].map((c) => (
        <div key={c}>
          <h2>{c}</h2>
          <div className="grid">
            {shown
              .filter((i) => i.category === c)
              .map((i) => (
                <article className="card food-card" key={i.id}>
                  <Photo item={i} />
                  <div className="card-body">
                    <div className="row food-badges">
                      <small
                        className={i.isVeg ? "diet-pill veg" : "diet-pill nonveg"}
                      >
                        {i.isVeg ? "Veg" : "Non-veg"}
                      </small>
                      <small
                        className={
                          i.is_available === false
                            ? "avail-pill unavailable"
                            : "avail-pill available"
                        }
                      >
                        {i.is_available === false ? "Unavailable" : "Available"}
                      </small>
                    </div>
                    <h3>{i.name}</h3>
                    <p className="card-desc">{getItemDescription(i)}</p>
                    <div className="row food-footer">
                      <b className="food-price">{money(i.pricePaise)}</b>
                      {i.is_available === false ? (
                        <small className="field-hint">Unavailable</small>
                      ) : active && x.isAvailable ? (
                        <Qty item={i} />
                      ) : (
                        <Link
                          className="btn light btn-sm"
                          to={"/create?r=" + id}
                        >
                          Start group
                        </Link>
                      )}
                    </div>
                  </div>
                </article>
              ))}
          </div>
        </div>
      ))}
    </>
  );
}
export { useShop, Action, Actions, Switch, Qty };
