import { useMutation, useQuery } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { useParams } from "react-router-dom";
import { Button, ErrorBox, Field, inputClass, Loading } from "../../components/ui";
import { ApiError, request } from "../../services/api";
import { normalizePhone, validateEmail, validatePhone } from "../../utils/validation";

interface FormContext {
  status: "open" | "already_submitted";
  student_first_name: string;
  parent_name?: string;
  program?: string;
  expires_at?: string;
}

function Shell({ children }: { children: React.ReactNode }) {
  return (
    <div className="flex min-h-screen items-start justify-center bg-slate-50 p-4 sm:p-10">
      <div className="w-full max-w-lg rounded-lg border border-slate-200 bg-white p-6 shadow-sm">
        <div className="mb-4 text-lg font-bold text-indigo-700">Alcovia</div>
        {children}
      </div>
    </div>
  );
}

export function ParentFormPage() {
  const { token = "" } = useParams();
  // The link token is the only credential: no admin session is sent from this page.
  const ctx = useQuery({
    queryKey: ["parent-form", token],
    queryFn: () => request<FormContext>(`/api/public/onboarding/${encodeURIComponent(token)}`, { token: null }),
    retry: false,
  });
  const [form, setForm] = useState({ parent_name: "", parent_phone: "", parent_email: "", relationship: "mother", student_phone: "", student_email: "", student_grade: "10", consent: false });
  const [errors, setErrors] = useState<Record<string, string>>({});
  const submit = useMutation({
    mutationFn: () =>
      request(`/api/public/onboarding/${encodeURIComponent(token)}`, {
        method: "POST",
        token: null,
        body: {
          ...form,
          parent_name: form.parent_name || ctx.data?.parent_name,
          parent_phone: normalizePhone(form.parent_phone),
          student_phone: form.student_phone ? normalizePhone(form.student_phone) : null,
          student_email: form.student_email || null,
        },
      }),
  });

  if (ctx.isLoading) return <Shell><Loading /></Shell>;
  if (ctx.error) {
    const e = ctx.error as ApiError;
    return (
      <Shell>
        <h1 className="text-lg font-semibold">{e.status === 410 ? "This link has expired" : "This link is not valid"}</h1>
        <p className="mt-2 text-sm text-slate-600">{e.message} Your Alcovia contact can send you a new one.</p>
      </Shell>
    );
  }
  const already = ctx.data?.status === "already_submitted" || (submit.error as ApiError | null)?.code === "already_submitted";
  if (submit.isSuccess || already) {
    return (
      <Shell>
        <h1 className="text-lg font-semibold">{submit.isSuccess ? "Thank you!" : "Already completed"}</h1>
        <p className="mt-2 text-sm text-slate-600">
          {ctx.data?.student_first_name}'s registration is complete. We've sent the app download link to you
          {form.student_phone ? " and your child" : ""}. Nothing else is needed right now.
        </p>
      </Shell>
    );
  }

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    const errs: Record<string, string> = {};
    if ((form.parent_name || ctx.data?.parent_name || "").trim().length < 2) errs.parent_name = "Required";
    const a = validatePhone(form.parent_phone, true);
    if (a) errs.parent_phone = a;
    const b = validateEmail(form.parent_email, true);
    if (b) errs.parent_email = b;
    const c = validatePhone(form.student_phone, false);
    if (c) errs.student_phone = c;
    if (!form.consent) errs.consent = "Please confirm to continue";
    setErrors(errs);
    if (!Object.keys(errs).length) submit.mutate();
  }

  const set = (k: keyof typeof form) => (e: { target: { value: string } }) => setForm({ ...form, [k]: e.target.value });

  return (
    <Shell>
      <h1 className="text-lg font-semibold">Register {ctx.data?.student_first_name} for {ctx.data?.program}</h1>
      <p className="mb-5 mt-1 text-sm text-slate-600">Takes about a minute. We'll send the app link as soon as you submit.</p>
      <form onSubmit={onSubmit} className="space-y-4" noValidate>
        <Field label="Your name" htmlFor="p-name" error={errors.parent_name}>
          <input id="p-name" className={inputClass} placeholder={ctx.data?.parent_name} value={form.parent_name} onChange={set("parent_name")} />
        </Field>
        <Field label="Relationship" htmlFor="p-rel">
          <select id="p-rel" className={inputClass} value={form.relationship} onChange={set("relationship")}>
            <option value="mother">Mother</option>
            <option value="father">Father</option>
            <option value="guardian">Guardian</option>
            <option value="other">Other</option>
          </select>
        </Field>
        <Field label="Your mobile (WhatsApp)" htmlFor="p-phone" error={errors.parent_phone} hint="With country code, e.g. +919876543210">
          <input id="p-phone" type="tel" className={inputClass} value={form.parent_phone} onChange={set("parent_phone")} />
        </Field>
        <Field label="Your email" htmlFor="p-email" error={errors.parent_email}>
          <input id="p-email" type="email" className={inputClass} value={form.parent_email} onChange={set("parent_email")} />
        </Field>
        <Field label={`${ctx.data?.student_first_name}'s mobile (optional)`} htmlFor="s-phone" error={errors.student_phone} hint="We'll send the app link here too">
          <input id="s-phone" type="tel" className={inputClass} value={form.student_phone} onChange={set("student_phone")} />
        </Field>
        <Field label="Grade" htmlFor="s-grade">
          <select id="s-grade" className={inputClass} value={form.student_grade} onChange={set("student_grade")}>
            {["6", "7", "8", "9", "10", "11", "12"].map((g) => <option key={g}>{g}</option>)}
          </select>
        </Field>
        <label className="flex items-start gap-2 text-sm">
          <input type="checkbox" className="mt-1" checked={form.consent} onChange={(e) => setForm({ ...form, consent: e.target.checked })} />
          <span>I agree to Alcovia contacting me and my child about the program on WhatsApp, SMS and email.</span>
        </label>
        {errors.consent && <p className="text-xs text-rose-600">{errors.consent}</p>}
        {submit.error ? <ErrorBox error={submit.error} /> : null}
        <Button variant="primary" type="submit" className="w-full" loading={submit.isPending}>
          Complete registration
        </Button>
      </form>
    </Shell>
  );
}
