import { useRef, useState, type ReactNode } from "react";
import { Link, NavLink } from "react-router";
import { bug } from "./bugs";
import { useStore } from "./store";

export function Layout({ children }: { children: ReactNode }) {
  const { cart, session, logout, setSearch } = useStore();
  const [searchOpen, setSearchOpen] = useState(false);
  const toggleRef = useRef<HTMLButtonElement>(null);
  // v3 (C4): closing the search also clears it, so the list never filters by hidden text.
  const closeSearch = () => {
    setSearchOpen(false);
    setSearch("");
  };
  const count = cart.reduce((n, item) => n + item.quantity, 0);

  return (
    <>
      <header className="header">
        <Link to="/" className="brand">
          Demo Shop
        </Link>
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
            <NavLink to="/login">Log in</NavLink>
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
      <footer className="footer">
        <p>Demo Shop is a practice target for Shakedown. Nothing here is for sale.</p>
        {/* Bug 3: the footer links to a page that doesn't exist (the server returns 404). A plain
            link, so the server's own 404 answers. The clean build uses the router (v3, C3): a
            full page load would empty the cart, which lives in memory. */}
        {bug(3) ? <a href="/return-policy">Returns policy</a> : <Link to="/returns">Returns policy</Link>}
      </footer>
    </>
  );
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
