import { usePageTitle } from "../usePageTitle";

// Benchmark v5 (A4): the page the footer's "Shipping information" should lead to (bug 20).
export function ShippingPage() {
  usePageTitle("Shipping information");
  return (
    <>
      <h1>Shipping information</h1>
      <p>Orders ship within two working days. Shipping is free over $50. (This is a demo shop.)</p>
    </>
  );
}
