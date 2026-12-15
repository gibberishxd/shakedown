import { ShieldCheck } from "lucide-react";
import { Card, CardContent } from "@/components/ui/card";
import { refusedSends } from "@/lib/read-only";

/** A5: a read-only run says so, and lists what it kept from the site. */
export function ReadOnlyPanel({ summary, final }: { summary: Record<string, unknown> | null; final: boolean }) {
  const refused = refusedSends(summary);
  return (
    <Card data-testid="read-only-panel">
      <CardContent className="flex gap-3 text-sm">
        <ShieldCheck className="size-5 shrink-0 text-emerald-600" />
        <div className="grid gap-2">
          <p className="font-medium">Read-only: this run never sends data to the site</p>
          <p className="text-muted-foreground">
            Forms, saves and other requests that would change something are stopped in our browser (signing in is the one
            exception). A request we stopped is never reported as the site&apos;s bug.
          </p>
          {final && refused.length === 0 && <p className="text-muted-foreground">Nothing had to be stopped.</p>}
          {refused.length > 0 && (
            <details>
              <summary className="cursor-pointer">
                {refused.length} request{refused.length === 1 ? "" : "s"} stopped
              </summary>
              <ul className="mt-2 grid gap-1">
                {refused.map((send) => (
                  <li key={send.request} className="break-all font-mono text-xs">
                    {send.request} <span className="text-muted-foreground">on {send.page}</span>
                  </li>
                ))}
              </ul>
            </details>
          )}
        </div>
      </CardContent>
    </Card>
  );
}
