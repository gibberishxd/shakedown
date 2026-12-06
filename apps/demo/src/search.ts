/** Benchmark v3 (run 10, R1): a space typed by habit or by autocomplete doesn't hide results. */
export function matchesSearch(name: string, query: string): boolean {
  return name.toLowerCase().includes(query.trim().toLowerCase());
}
