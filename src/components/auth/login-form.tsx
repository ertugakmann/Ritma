"use client";

import { useState, type FormEvent } from "react";
import Link from "next/link";
import { apiRequest } from "@/lib/api/client";
import { normalizeEmail, validateLogin, type FieldErrors } from "@/lib/auth/forms";
import type { LoginRequest, User } from "@/types/auth";
import { AuthCard, FormMessage, PasswordField, SubmitButton, TextField } from "./auth-parts";
import { useAuthForm } from "./use-auth-form";

export function LoginForm() {
  const { submit, message, fieldErrors: serverErrors, busy } = useAuthForm("login");
  const [clientErrors, setClientErrors] = useState<FieldErrors>({});
  const errors = { ...serverErrors, ...clientErrors };

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const email = String(form.get("email") ?? "");
    const password = String(form.get("password") ?? "");

    const found = validateLogin({ email, password });
    setClientErrors(found);
    if (Object.keys(found).length > 0) return;

    const body: LoginRequest = { email: normalizeEmail(email), password };
    void submit(() => apiRequest<User>("/auth/login", { method: "POST", body }));
  }

  return (
    <AuthCard title="Welcome back" description="Sign in to continue your training.">
      <form onSubmit={onSubmit} noValidate className="flex flex-col gap-4">
        <FormMessage message={message} />
        <TextField label="Email" name="email" type="email" autoComplete="email" inputMode="email" autoCapitalize="none" spellCheck={false} required error={errors.email} />
        <PasswordField label="Password" name="password" autoComplete="current-password" required error={errors.password} />
        <SubmitButton busy={busy} busyText="Signing in…">Sign in</SubmitButton>
      </form>
      <p className="mt-6 text-center text-sm text-fg-muted">
        New to Ritma?{" "}
        <Link href="/register" className="font-medium text-accent hover:underline">
          Create an account
        </Link>
      </p>
    </AuthCard>
  );
}
