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

const Context = createContext(null),
  useShop = () => useContext(Context);
const key = configuredMock ? "bs-campus-v2" : "bs-combo-sandbox-v1";
const read = () => JSON.parse(localStorage.getItem(key) || "{}");
const Action = ({ to, children, light }) => (
  <Link className={"btn " + (light ? "light" : "")} to={to}>
    {children}
  </Link>
);
function Photo({ item }) {
  const { mock } = useShop();
  return (
    <img
      alt={item.name}
      src={mock ? "/" + item.id + ".jpg" : catalogPhoto(item.id)}
      onError={(e) => handleImageError(e, "Food")}
    />
  );
}
export default function App() {
  const { pathname } = useLocation();
  const portal = /^\/(partner|smart-combos|combo-details)(\/|$)/.test(pathname);
  const demo = portal || sessionStorage.getItem("bs-combo-view") === "1";
  useEffect(() => {
    if (portal && !configuredMock) sessionStorage.setItem("bs-combo-view", "1");
  }, [portal]);
  return (
    <Workspace
      key={String(configuredMock || demo)}
      mock={configuredMock || demo}
    />
  );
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
  const campus = data.campus || catalog?.campuses[0]?.id,
    rows = catalog?.rows.filter((r) => mock || r.campus_id === campus) || [],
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
        groups,
        update,
        run,
        mutate,
        leave,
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
        <ModeBar sandbox={mock && !configuredMock} />
        <div className="row meta">
          <span>
            <MapPin size={16} />
            {catalog?.campuses.find((x) => x.id === campus)?.name}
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
        {toast && <aside role="status">{toast}</aside>}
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
  return (
    <select
      aria-label="Campus"
      disabled={g && !g.closed}
      value={campus}
      onChange={(e) => save({ ...data, campus: e.target.value })}
    >
      {catalog.campuses.map((c) => (
        <option key={c.id} value={c.id}>
          {c.name}
        </option>
      ))}
    </select>
  );
}
function Home({ dashboard }) {
  const { mock } = useShop();
  const { g, b, history, rows } = useShop();
  return (
    <>
      {dashboard ? (
        <>
          <h1>
            Welcome,{" "}
            {g?.members.find((m) => m.id === g.active)?.name || "foodie"}!
          </h1>
          <Actions />
          {g ? (
            <section>
              <h2>
                {g.name} ·{" "}
                {g.closed
                  ? mock
                    ? "Confirmed"
                    : "Finalized"
                  : g.items.length + " cart lines"}
              </h2>
              <Link to="/cart">
                {money(b.finalGroupTotalPaise)} total ·{" "}
                {money(b.savings.estimatedTotalSavingsPaise)} estimated savings
                →
              </Link>
            </section>
          ) : (
            <p>No active group</p>
          )}
          <Explore />
          <h2>Recent orders</h2>
          {history.length ? (
            <History list={history.slice(0, 3)} />
          ) : (
            <p>
              {mock
                ? "No completed checkouts yet."
                : "Order history is unavailable in backend mode."}
            </p>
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
          <div className="grid">
            {rows.slice(0, 3).map((x) => (
              <Card key={x.id} x={x} />
            ))}
          </div>
        </>
      )}
    </>
  );
}
function Card({ x }) {
  const { mock } = useShop();
  return (
    <Link className="card" to={"/menu/" + x.id}>
      <Photo item={x} />
      <div>
        <div className="row">
          <b>{x.name}</b>
          {x.rating && (
            <small className="rating">
              <Star size={13} fill="currentColor" />
              {x.rating}
            </small>
          )}
        </div>
        <p>{x.cuisines.join(" · ")}</p>
        <span>
          <Clock size={15} />
          {x.isAvailable ? x.deliveryTimeMins + " min" : "Closed"}{" "}
          {mock && " · " + money(x.priceForTwoPaise) + " for two"}
        </span>
        {x.offerBadge && (
          <strong>
            <TicketPercent size={16} />
            {x.offerBadge}
          </strong>
        )}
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
  const { mock } = useShop();
  const { rows, campus } = useShop(),
    [q, Q] = useState(""),
    [cat, C] = useState(""),
    [flags, F] = useState({}),
    [sort, S] = useState(mock ? "rating" : "deliveryTimeMins");

  const query = mock ? "" : q.trim();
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
  const found = filter(
    query ? results?.matches || [] : rows,
    mock ? q : "",
    cat,
    flags,
    sort,
  );

  return (
    <>
      <h2>Find your next bite</h2>
      <label className="search">
        <Search />
        <input
          maxLength={100}
          placeholder="Search restaurants or cuisine"
          value={q}
          onChange={(e) => Q(e.target.value)}
        />
      </label>
      <div className="wrap">
        {(mock
          ? FOOD_CATEGORIES.map((c) => c.label)
          : ["All", ...new Set(rows.flatMap((r) => r.cuisines))]
        ).map((c) => (
          <button
            key={c}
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
            <label key={k}>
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
      <div className="grid">
        {found.map((x) => (
          <Card key={x.id} x={x} />
        ))}
      </div>
      {query && !results ? (
        <p role="status">Searching restaurants…</p>
      ) : results?.error ? (
        <p role="alert">{results.error}</p>
      ) : (
        !found.length && (
          <p>No matches. Try another cuisine or clear a filter.</p>
        )
      )}
    </>
  );
}
function GroupForm({ joining }) {
  const { mock } = useShop();
  const { rows, groups, update, campus, nav, run, g } = useShop(),
    [code, set] = useState("");
  const preview = mock ? groups[code] : undefined,
    selected = new URLSearchParams(location.search).get("r");
  function submit(e) {
    e.preventDefault();
    const f = Object.fromEntries(new FormData(e.target));
    run(async () => {
      const name = f.host.trim();
      if (!name || (!joining && !f.name.trim())) throw Error("Enter a name");
      if (!mock && g && !g.closed)
        throw Error("Finish your current group first");
      if (mock)
        update(
          joining
            ? join(preview, name)
            : create({ ...f, host: name, max: Number(f.max), campus }),
        );
      else {
        const session = await server.request(
          joining ? "groups/join" : "groups",
          joining
            ? { join_code: code, display_name: name }
            : {
                display_name: name,
                title: f.name,
                campus_id: campus,
                restaurant_id: f.rid,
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
          </label>
          <label>
            Restaurant
            <select required name="rid" defaultValue={selected || undefined}>
              {rows
                .filter((x) => x.isAvailable)
                .map((r) => (
                  <option key={r.id} value={r.id}>
                    {r.name}
                  </option>
                ))}
            </select>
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
      <button>{joining ? "Join" : "Create cart"}</button>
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
  const { mock } = useShop();
  const { rows, g, b, run } = useShop(),
    id = useLocation().pathname.split("/").pop(),
    x = rows.find((r) => r.id === id);
  const [items, set] = useState(x?.menu),
    [veg, V] = useState(false),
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
      <section>
        {failed ? (
          <button onClick={fetchMenu}>Retry menu</button>
        ) : (
          "Loading menu…"
        )}{" "}
        <Link to="/food">Back to restaurants</Link>
      </section>
    );
  const active = g && !g.closed && g.rid === id,
    shown = items?.filter((i) => !veg || i.isVeg);
  return (
    <>
      <Link to="/food">← Explore</Link>
      <h1>{x.name}</h1>
      <p>
        {x.cuisines.join(" · ")} · {x.deliveryTimeMins} min · {x.offerBadge}
      </p>
      {!x.isAvailable ? (
        <strong>Restaurant closed</strong>
      ) : active ? (
        <section className="row">
          <Switch />
          <Action to="/cart">Cart · {money(b.finalGroupTotalPaise)}</Action>
        </section>
      ) : g && !g.closed ? (
        <p>
          Your cart belongs to another restaurant.{" "}
          <Link to="/cart">View group</Link>
        </p>
      ) : (
        <Action to={"/create?r=" + id}>Create Group to add items</Action>
      )}
      <div className="wrap">
        <label>
          <input type="checkbox" checked={veg} onChange={() => V(!veg)} />
          Vegetarian dishes
        </label>
      </div>
      {shown && !shown.length && <p>No dishes available.</p>}
      {[...new Set(shown?.map((i) => i.category))].map((c) => (
        <div key={c}>
          <h2>{c}</h2>
          <div className="grid">
            {shown
              .filter((i) => i.category === c)
              .map((i) => (
                <article className="card" key={i.id}>
                  <Photo item={i} />
                  <div>
                    <small>{i.isVeg ? "🟢 Veg" : "🔴 Non-veg"}</small>
                    <h3>{i.name}</h3>
                    <p>{i.description}</p>
                    <div className="row">
                      <b>{money(i.pricePaise)}</b>
                      {i.is_available === false
                        ? "Unavailable"
                        : active && x.isAvailable && <Qty item={i} />}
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
