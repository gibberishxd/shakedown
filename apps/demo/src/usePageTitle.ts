import { useEffect } from "react";
import { useLocation } from "react-router";

/** The page's title, and (benchmark v3, B3) the sharing tags that name the page. */
export function usePageTitle(title: string): void {
  const { pathname } = useLocation();
  useEffect(() => {
    const full = `${title} · Demo Shop`;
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
