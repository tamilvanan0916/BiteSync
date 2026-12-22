import { lazy, Suspense } from "react";
import { Link, useLocation, useParams } from "react-router-dom";
import { Store, GraduationCap } from "lucide-react";
import { Discovery, Details } from "./Student";
import "./combos.css";
const Partner = lazy(() => import("./Partner"));
export function ModeBar({ sandbox, live }) {
  const partner = useLocation().pathname.startsWith("/partner");
  return (
    <div className="rolebar">
      <div>
        <Link className={!partner ? "chosen" : ""} to="/smart-combos">
          <GraduationCap size={17} /> Student View
        </Link>
        <Link className={partner ? "chosen" : ""} to="/partner/dashboard">
          <Store size={16} /> Partner View
        </Link>
      </div>
      <small>
        {live
          ? "FastAPI v0.7.0 · Simulated catalog · Role preview only"
          : sandbox
            ? "Isolated combo demo · Local carts only · Roles are simulated"
            : "Smart Combo demo · Role preview only"}
      </small>
      {sandbox && (
        <button
          className="light"
          onClick={() => {
            sessionStorage.removeItem("bs-combo-view");
            location.assign("/");
          }}
        >
          Return to FastAPI
        </button>
      )}
    </div>
  );
}
export function ComboRoutes() {
  const { id } = useParams();
  const path = useLocation().pathname;
  if (path.startsWith("/partner"))
    return (
      <Suspense fallback={<div className="skeleton">Loading insights…</div>}>
        <Partner />
      </Suspense>
    );
  return id ? <Details key={id} id={id} /> : <Discovery />;
}
