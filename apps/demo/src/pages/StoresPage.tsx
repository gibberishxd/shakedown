import { useEffect, useRef, useState } from "react";
import { bug } from "../bugs";
import { usePageTitle } from "../usePageTitle";

/**
 * Benchmark v5 (A9): our store, with a map. Bug 21: the map zooms on every mouse-wheel turn and
 * stops the page from scrolling while the pointer is over it; the clean build zooms only with
 * Ctrl held (as embedded maps do) and lets the wheel scroll the page.
 */
export function StoresPage() {
  usePageTitle("Our store");
  const map = useRef<HTMLDivElement>(null);
  const [zoom, setZoom] = useState(1);
  useEffect(() => {
    const el = map.current;
    if (!el) return;
    const onWheel = (event: WheelEvent) => {
      if (!bug(21) && !event.ctrlKey) return; // the page scrolls
      event.preventDefault();
      setZoom((z) => Math.min(4, Math.max(1, z - Math.sign(event.deltaY) * 0.25)));
    };
    el.addEventListener("wheel", onWheel, { passive: false });
    return () => el.removeEventListener("wheel", onWheel);
  }, []);
  return (
    <>
      <h1>Our store</h1>
      <p>Visit us at 12 Market Street, open every day from 9 to 18.</p>
      <p>Free parking behind the building; the entrance is on the corner.</p>
      <div className="store-map" ref={map} id="store-map" aria-label="Map of the store's location" role="img">
        <div className="store-map__tiles" style={{ transform: `scale(${zoom})` }}>
          <span className="store-map__pin" aria-hidden="true" />
        </div>
      </div>
      <h2>Getting here</h2>
      <p>By bus: lines 4 and 12 stop at Market Square, two minutes away.</p>
      <p>By train: Central Station is a ten-minute walk down Market Street.</p>
      <p>By bike: racks in front of the entrance.</p>
      <h2>Opening hours</h2>
      <p>Monday to Sunday, 9:00 to 18:00. Closed on public holidays.</p>
    </>
  );
}
