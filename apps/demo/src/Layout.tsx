import { useEffect, useRef, useState, type ReactNode } from "react";
import { Link, NavLink } from "react-router";
import { bug } from "./bugs";
import { useRates, useUpdates } from "./live";
import { useStore } from "./store";

export function Layout({ children }: { children: ReactNode }) {
  const { cart, session, logout, setSearch } = useStore();
  const [searchOpen, setSearchOpen] = useState(false);
  const [helpOpen, setHelpOpen] = useState(false);
  const toggleRef = useRef<HTMLButtonElement>(null);
  // v3 (C4): closing the search also clears it, so the list never filters by hidden text.
  const closeSearch = () => {
    setSearchOpen(false);
    setSearch("");
  };
  const count = cart.reduce((n, item) => n + item.quantity, 0);
  // v5: the header is sticky and turns compact once the page is scrolled.
  const [compact, setCompact] = useState(false);
  useEffect(() => {
    const onScroll = () => setCompact(window.scrollY > 120);
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, []);

  return (
    <>
      <header className={compact ? "header compact" : "header"}>
        <Link to="/" className="brand">
          Demo Shop
        </Link>
        <UpdatesDot />
        <nav aria-label="Main">
          <NavLink to="/">Shop</NavLink>
          <NavLink to="/cart">Cart ({count})</NavLink>
          <NavLink to="/profile">Profile</NavLink>
          {session && <NavLink to="/orders">My orders</NavLink>}
          {session ? (
            <button type="button" className="link-button" onClick={logout}>
              Log out
            </button>
          ) : (
            <span className="login-slot">
              <NavLink to="/login">Log in</NavLink>
              {/* Bug 15 (v5): the compact header lays a copy of "Log in" on top of the real link,
                  with no link behind it: Log in works at the top of a page and does nothing once
                  the page is scrolled. */}
              {bug(15) && compact && (
                <span className="login-copy" aria-hidden="true" tabIndex={-1}>
                  Log in
                </span>
              )}
            </span>
          )}
          {/* Bug 4 (part 2): an icon-only button with no accessible name. */}
          <button
            type="button"
            className="icon-button"
            data-testid="search-button"
            aria-label={bug(4) ? undefined : "Search"}
            aria-expanded={searchOpen}
            aria-controls={searchOpen ? "search-panel" : undefined}
            ref={toggleRef}
            onClick={() => (searchOpen ? closeSearch() : setSearchOpen(true))}
          >
            <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true">
              <circle cx="11" cy="11" r="7" stroke="currentColor" strokeWidth="2" fill="none" />
              <line x1="16" y1="16" x2="21" y2="21" stroke="currentColor" strokeWidth="2" />
            </svg>
          </button>
        </nav>
      </header>
      {searchOpen && (
        <SearchBar
          onEscape={() => {
            closeSearch();
            toggleRef.current?.focus();
          }}
        />
      )}
      <main className="main">{children}</main>
      <footer className={bug(22) ? "footer" : "footer footer--room"}>
        <p>Demo Shop is a practice target for Shakedown. Nothing here is for sale.</p>
        {/* Bug 3: the footer links to a page that doesn't exist (the server returns 404). A plain
            link, so the server's own 404 answers. The clean build uses the router (v3, C3): a
            full page load would empty the cart, which lives in memory. */}
        {bug(3) ? <a href="/return-policy">Returns policy</a> : <Link to="/returns">Returns policy</Link>}{" "}
        {/* Bug 20 (v5, A4): the footer's "Shipping information" leads to the home page. */}
        <Link to={bug(20) ? "/" : "/shipping"}>Shipping information</Link>{" "}
        <Link to="/stores">Our store</Link>
        <UpdatesNote />
        <UpdatesStatus />
        <RatesNote />
        {/* Bug 22 (v5, A9): on a phone the floating Help button sits on this link at the end of
            the page, and the page can't scroll any further; the clean footer leaves room. */}
        <p className="footer-end">
          <a href="#top" onClick={(e) => { e.preventDefault(); window.scrollTo(0, 0); }}>
            Back to top
          </a>
        </p>
      </footer>
      <button type="button" className="help-button" aria-label="Help" onClick={() => setHelpOpen(!helpOpen)}>
        ?
      </button>
      {helpOpen && (
        <p className="help-note" role="status">
          Help is on its way: write to help@example.com.
        </p>
      )}
    </>
  );
}

// Benchmark v5 (A3): three parts of the page that show the store's updates (src/live.ts).
function UpdatesNote() {
  const updates = useUpdates();
  return updates ? <p className="footer-note">{updates.unread} store updates</p> : null;
}

function UpdatesStatus() {
  const updates = useUpdates();
  return (
    <p className="sr-only" role="status">
      {updates ? `${updates.unread} store updates` : ""}
    </p>
  );
}

function UpdatesDot() {
  const updates = useUpdates();
  return updates && updates.unread > 0 ? <span className="updates-dot" aria-hidden="true" /> : null;
}

function RatesNote() {
  const rates = useRates();
  return rates ? (
    <p className="footer-note">
      Prices in {rates.base}; exchange rates from {rates.updated.slice(0, 10)}.
    </p>
  ) : null;
}

function SearchBar({ onEscape }: { onEscape: () => void }) {
  const { search, setSearch } = useStore();
  return (
    <div className="search" id="search-panel">
      <label htmlFor="search-input">Search products</label>
      <input
        id="search-input"
        type="search"
        value={search}
        onChange={(event) => setSearch(event.target.value)}
        onKeyDown={(event) => {
          if (event.key === "Escape") onEscape();
        }}
      />
    </div>
  );
}
