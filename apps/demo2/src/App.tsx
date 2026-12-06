import { useEffect, type ReactNode } from "react";
import { BrowserRouter, Link, NavLink, Route, Routes, useLocation } from "react-router";
import { BookingsPage } from "./pages/BookingsPage";
import { RoomList } from "./pages/RoomList";
import { RoomPage } from "./pages/RoomPage";

/** The page's title, and (v4, H3) the sharing tags that name the page. */
export function usePageTitle(title: string): void {
  const { pathname } = useLocation();
  useEffect(() => {
    const full = title + " · Harbor Rooms";
    document.title = full;
    const url = new URL(pathname, window.location.origin).href;
    setAttribute('meta[property="og:title"]', "content", full);
    setAttribute('meta[property="og:url"]', "content", url);
    setAttribute('meta[property="og:image"]', "content", new URL("/og-image.png", url).href);
    setAttribute('link[rel="canonical"]', "href", url);
  }, [title, pathname]);
}

function setAttribute(selector: string, name: string, value: string): void {
  document.head.querySelector(selector)?.setAttribute(name, value);
}

function Layout({ children }: { children: ReactNode }) {
  return (
    <>
      <header className="header">
        <Link to="/" className="brand">
          Harbor Rooms
        </Link>
        <nav className="nav">
          {/* v4 (H1): NavLink marks the current page (aria-current="page"). */}
          <NavLink to="/" end>
            Rooms
          </NavLink>
          <NavLink to="/bookings">My bookings</NavLink>
        </nav>
      </header>
      <main className="main">{children}</main>
      <footer className="footer">Harbor Rooms · 4 Quay Street</footer>
    </>
  );
}

function NotFound() {
  usePageTitle("Not found");
  return <h1>Page not found</h1>;
}

export function App() {
  return (
    <BrowserRouter>
      <Layout>
        <Routes>
          <Route path="/" element={<RoomList />} />
          <Route path="/rooms/:id" element={<RoomPage />} />
          <Route path="/bookings" element={<BookingsPage />} />
          <Route path="*" element={<NotFound />} />
        </Routes>
      </Layout>
    </BrowserRouter>
  );
}
