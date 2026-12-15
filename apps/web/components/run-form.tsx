"use client";

import { Loader2, Play } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { RadioGroup, RadioGroupItem } from "@/components/ui/radio-group";
import { Textarea } from "@/components/ui/textarea";
import { DEEP_MODEL_LABELS, DEEP_MODELS, type FieldErrors } from "@/lib/targets";

/** A workspace model offered in the picker. Only ones that passed Test connection can run. */
export type PickerModel = { id: string; label: string; model: string; usable: boolean; isDefault: boolean };
type Props = { demoUrl: string; models?: PickerModel[]; serverModel?: string };

export const SERVER_DEFAULT = "";

/** The picker's starting value: the workspace default if it's usable, else the server's model. */
export function initialModel(models: PickerModel[]): string {
  return models.find((m) => m.isDefault && m.usable)?.id ?? SERVER_DEFAULT;
}

export async function startRun(body: { targetUrl: string; mode: string; focus?: string; modelConfigId?: string; engineModel?: string; readOnly?: boolean }) {
  const response = await fetch("/api/runs", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const data = await response.json().catch(() => ({}));
  if (response.ok) return { id: data.id as string };
  return { errors: (data.errors ?? { targetUrl: "Something went wrong. Try again." }) as FieldErrors };
}

export function RunForm({ demoUrl, models = [], serverModel = "the server's default model" }: Props) {
  const router = useRouter();
  const [modelConfigId, setModelConfigId] = useState(() => initialModel(models));
  const [targetUrl, setTargetUrl] = useState("");
  const [mode, setMode] = useState("passive");
  const [focus, setFocus] = useState("");
  const [engineModel, setEngineModel] = useState<string>(DEEP_MODELS[0]);
  const [readOnly, setReadOnly] = useState(false);
  const [errors, setErrors] = useState<FieldErrors>({});
  const [submitting, setSubmitting] = useState(false);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setSubmitting(true);
    const result = await startRun({
      targetUrl,
      mode,
      focus,
      modelConfigId: modelConfigId || undefined,
      engineModel: mode === "deep" ? engineModel : undefined,
      readOnly: mode !== "passive" && readOnly ? true : undefined,
    });
    if ("id" in result) {
      router.push(`/runs/${result.id}`);
      return;
    }
    setErrors(result.errors);
    setSubmitting(false);
  };

  return (
    <form onSubmit={submit} noValidate className="grid gap-5">
      <div className="grid gap-2">
        <Label htmlFor="target-url">URL to test</Label>
        <Input
          id="target-url"
          name="targetUrl"
          type="url"
          inputMode="url"
          placeholder="https://your-app.com"
          value={targetUrl}
          onChange={(event) => setTargetUrl(event.target.value)}
          aria-invalid={Boolean(errors.targetUrl)}
          aria-describedby={errors.targetUrl ? "target-url-error" : undefined}
        />
        {errors.targetUrl ? (
          <p id="target-url-error" className="text-sm text-destructive">
            {errors.targetUrl}
          </p>
        ) : (
          <button
            type="button"
            className="w-fit text-left text-sm text-muted-foreground underline-offset-4 hover:underline"
            onClick={() => setTargetUrl(demoUrl)}
          >
            No app handy? Use the demo shop ({demoUrl})
          </button>
        )}
      </div>

      <fieldset className="grid gap-2">
        <legend className="mb-2 text-sm font-medium">Mode</legend>
        <RadioGroup value={mode} onValueChange={setMode} className="grid gap-3 sm:grid-cols-3">
          <ModeOption
            value="passive"
            title="Passive scan"
            text="Visits pages and follows links. Never types, submits or clicks buttons. Safe on any public site."
          />
          <ModeOption
            value="interactive"
            title="Interactive test"
            text="Also fills forms and walks through flows. Only on the demo shop and domains you've verified."
          />
          <ModeOption
            value="deep"
            title="Deep test"
            text="Maps the app, plans its tests and checks every viewport, with screenshots and measurements. Takes up to an hour; costs more."
          />
        </RadioGroup>
        {errors.mode && <p className="text-sm text-destructive">{errors.mode}</p>}
        {mode === "deep" && (
          <div className="mt-2 grid gap-2">
            <Label htmlFor="engine-model">Deep mode model</Label>
            <select
              id="engine-model"
              value={engineModel}
              onChange={(event) => setEngineModel(event.target.value)}
              className="h-9 w-full rounded-md border bg-transparent px-3 text-sm sm:w-fit"
              aria-invalid={Boolean(errors.engineModel)}
            >
              {DEEP_MODELS.map((m) => (
                <option key={m} value={m}>
                  {DEEP_MODEL_LABELS[m]}
                </option>
              ))}
            </select>
            {errors.engineModel && <p className="text-sm text-destructive">{errors.engineModel}</p>}
          </div>
        )}
        {mode !== "passive" && (
          <label htmlFor="read-only" className="mt-2 flex cursor-pointer items-start gap-3 text-sm">
            <input
              id="read-only"
              type="checkbox"
              checked={readOnly}
              onChange={(event) => setReadOnly(event.target.checked)}
              className="mt-0.5 size-4"
            />
            <span className="grid gap-1">
              <span className="font-medium">Live site: never send data</span>
              <span className="text-muted-foreground">
                Read-only. The test still clicks and types, but nothing that would change your data leaves the browser:
                forms, saves and other requests are stopped (signing in still works). Findings that need a submit are missed.
              </span>
            </span>
          </label>
        )}
        {errors.readOnly && <p className="text-sm text-destructive">{errors.readOnly}</p>}
      </fieldset>

      <div className="grid gap-2">
        <Label htmlFor="focus">
          Focus <span className="font-normal text-muted-foreground">(optional)</span>
        </Label>
        <Textarea
          id="focus"
          name="focus"
          rows={2}
          placeholder="e.g. test checkout, or test sign-up"
          value={focus}
          onChange={(event) => setFocus(event.target.value)}
        />
        {errors.focus && <p className="text-sm text-destructive">{errors.focus}</p>}
      </div>

      {models.length > 0 && (
        <div className="grid gap-2">
          <Label htmlFor="model">Model</Label>
          <select
            id="model"
            value={modelConfigId}
            onChange={(event) => setModelConfigId(event.target.value)}
            className="h-9 w-full rounded-md border bg-transparent px-3 text-sm sm:w-fit"
            aria-invalid={Boolean(errors.model)}
          >
            <option value={SERVER_DEFAULT}>Server default ({serverModel})</option>
            {models.map((m) => (
              <option key={m.id} value={m.id} disabled={!m.usable}>
                {m.label} · {m.model}
                {m.usable ? "" : " (not tested)"}
              </option>
            ))}
          </select>
          {errors.model && <p className="text-sm text-destructive">{errors.model}</p>}
        </div>
      )}

      <Button type="submit" size="lg" disabled={submitting} className="w-full sm:w-fit">
        {submitting ? <Loader2 className="animate-spin" /> : <Play />}
        Start test
      </Button>
    </form>
  );
}

function ModeOption({ value, title, text }: { value: string; title: string; text: string }) {
  const id = `mode-${value}`;
  return (
    <Label
      htmlFor={id}
      className="flex cursor-pointer items-start gap-3 rounded-lg border p-3 font-normal has-[[data-state=checked]]:border-primary has-[[data-state=checked]]:bg-primary/5"
    >
      <RadioGroupItem id={id} value={value} className="mt-0.5" />
      <span className="grid gap-1">
        <span className="font-medium">{title}</span>
        <span className="text-sm text-muted-foreground">{text}</span>
      </span>
    </Label>
  );
}
