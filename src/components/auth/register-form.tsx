"use client";

import { useState, useSyncExternalStore, type FormEvent } from "react";
import Link from "next/link";
import { apiRequest } from "@/lib/api/client";
import {
  browserTimezone,
  listTimezones,
  normalizeEmail,
  validateRegister,
  type FieldErrors,
} from "@/lib/auth/forms";
import type { RegisterRequest, User } from "@/types/auth";
import { AuthCard, FormMessage, PasswordField, SelectField, SubmitButton, TextField } from "./auth-parts";
import { useAuthForm } from "./use-auth-form";

// Timezone data only exists in the browser. useSyncExternalStore gives the server and the
// first client render the same empty value, then switches to the real one without a
// hydration mismatch.
const NO_ZONES: string[] = [];
let cachedZones: string[] | null = null;
const noSubscribe = () => () => {};
const getZones = () => (cachedZones ??= listTimezones());
const getServerZones = () => NO_ZONES;
const getBrowserZone = () => browserTimezone() ?? "";
const getServerZone = () => "";

export function RegisterForm() {
  const { submit, message, fieldErrors: serverErrors, busy } = useAuthForm("register");
  const [clientErrors, setClientErrors] = useState<FieldErrors>({});
  const errors = { ...serverErrors, ...clientErrors };

  const zones = useSyncExternalStore(noSubscribe, getZones, getServerZones);
  const detected = useSyncExternalStore(noSubscribe, getBrowserZone, getServerZone);
  const [chosenZone, setChosenZone] = useState<string | null>(null);
  const timezone = chosenZone ?? (zones.includes(detected) ? detected : "UTC");

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const email = String(form.get("email") ?? "");
    const password = String(form.get("password") ?? "");
    const confirmPassword = String(form.get("confirmPassword") ?? "");

    const found = validateRegister({ email, password, confirmPassword, timezone }, zones);
    setClientErrors(found);
    if (Object.keys(found).length > 0) return;

    const body: RegisterRequest = { email: normalizeEmail(email), password, timezone };
    void submit(() => apiRequest<User>("/auth/register", { method: "POST", body }));
  }

  return (
    <AuthCard title="Create your account" description="Start tracking your consistency.">
      <form onSubmit={onSubmit} noValidate className="flex flex-col gap-4">
        <FormMessage message={message} />
        <TextField label="Email" name="email" type="email" autoComplete="email" inputMode="email" autoCapitalize="none" spellCheck={false} required error={errors.email} />
        <PasswordField label="Password" name="password" autoComplete="new-password" required error={errors.password} />
        <p className="-mt-2 text-xs text-fg-subtle">12 to 128 characters. A few unrelated words make a strong password.</p>
        <PasswordField label="Confirm password" name="confirmPassword" autoComplete="new-password" required error={errors.confirmPassword} />
        <SelectField label="Timezone" name="timezone" value={timezone} onChange={(e) => setChosenZone(e.target.value)} disabled={zones.length === 0} error={errors.timezone}>
          {zones.map((zone) => (
            <option key={zone} value={zone}>
              {zone}
            </option>
          ))}
        </SelectField>
        <SubmitButton busy={busy} busyText="Creating account…">Create account</SubmitButton>
      </form>
      <p className="mt-6 text-center text-sm text-fg-muted">
        Already have an account?{" "}
        <Link href="/login" className="font-medium text-accent hover:underline">
          Sign in
        </Link>
      </p>
    </AuthCard>
  );
}
