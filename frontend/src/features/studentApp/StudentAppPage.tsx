import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { Button, ErrorBox, Field, inputClass, Loading } from "../../components/ui";
import { request } from "../../services/api";
import type { Question } from "../../types/api";

export const STUDENT_TOKEN_KEY = "alcovia.studentToken";

type Screen =
  | { status: "not_started" }
  | { status: "completed"; message: string }
  | { status: "in_progress"; version: number; progress: { answered: number }; question: Question };

interface Me {
  enrollment_ref: string;
  student_first_name: string;
  stage: string;
  today: string;
  questionnaire: Screen;
  recent_logs: { log_date: string; minutes: number }[];
}

/** Stand-in for the Android app: same endpoints the real app would call. */
export function StudentAppPage() {
  const [token, setToken] = useState(() => localStorage.getItem(STUDENT_TOKEN_KEY));
  if (!token) return <Frame><Login onToken={(t) => { localStorage.setItem(STUDENT_TOKEN_KEY, t); setToken(t); }} /></Frame>;
  return (
    <Frame onLogout={() => { localStorage.removeItem(STUDENT_TOKEN_KEY); setToken(null); }}>
      <Home token={token} />
    </Frame>
  );
}

function Frame({ children, onLogout }: { children: React.ReactNode; onLogout?: () => void }) {
  return (
    <div className="flex min-h-screen items-start justify-center bg-slate-200 p-4 sm:p-8">
      <div className="w-full max-w-sm overflow-hidden rounded-3xl border-8 border-slate-800 bg-white shadow-xl">
        <div className="flex items-center justify-between bg-indigo-700 px-4 py-3 text-white">
          <span className="font-semibold">Alcovia</span>
          {onLogout && <button className="text-xs underline" onClick={onLogout}>Log out</button>}
        </div>
        <div className="min-h-[28rem] p-4">{children}</div>
      </div>
    </div>
  );
}

function Login({ onToken }: { onToken: (t: string) => void }) {
  const [ref, setRef] = useState("");
  const [code, setCode] = useState("");
  const login = useMutation({
    mutationFn: () => request<{ token: string }>("/api/app/login", { method: "POST", token: null, body: { enrollment_ref: ref, access_code: code } }),
    onSuccess: (r) => onToken(r.token),
  });
  return (
    <form className="space-y-3" onSubmit={(e: FormEvent) => { e.preventDefault(); login.mutate(); }}>
      <h1 className="text-lg font-semibold">Log in</h1>
      <Field label="Enrollment ID" htmlFor="ref"><input id="ref" className={inputClass} value={ref} onChange={(e) => setRef(e.target.value)} placeholder="ENR-…" /></Field>
      <Field label="Login code" htmlFor="code" hint="From your welcome message"><input id="code" className={inputClass} value={code} onChange={(e) => setCode(e.target.value)} /></Field>
      {login.error ? <ErrorBox error={login.error} /> : null}
      <Button variant="primary" className="w-full" type="submit" loading={login.isPending}>Log in</Button>
    </form>
  );
}

function Home({ token }: { token: string }) {
  const qc = useQueryClient();
  const me = useQuery({ queryKey: ["student-me", token], queryFn: () => request<Me>("/api/app/me", { token }) });
  const answer = useMutation({
    mutationFn: (body: { question_id: string; value: unknown }) => request<Screen>("/api/app/questionnaire/answers", { method: "POST", token, body }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["student-me"] }),
  });
  if (me.isLoading) return <Loading />;
  if (me.error || !me.data) return <ErrorBox error={me.error} onRetry={me.refetch} />;
  const s = me.data.questionnaire;
  return (
    <div className="space-y-4">
      <h1 className="text-lg font-semibold">Hi {me.data.student_first_name} 👋</h1>
      {s.status === "in_progress" && (
        <QuestionView key={s.question.id} q={s.question} answered={s.progress.answered} busy={answer.isPending} error={answer.error}
          onSubmit={(value) => answer.mutate({ question_id: s.question.id, value })} />
      )}
      {s.status === "completed" && <div className="rounded-md bg-emerald-50 p-3 text-sm text-emerald-800">{s.message}</div>}
      {me.data.stage === "onboarded" && <StudyLog token={token} today={me.data.today} logs={me.data.recent_logs} />}
    </div>
  );
}

function QuestionView({ q, answered, busy, error, onSubmit }: { q: Question; answered: number; busy: boolean; error: unknown; onSubmit: (v: unknown) => void }) {
  const [value, setValue] = useState<unknown>(q.type === "multi_choice" ? [] : "");
  return (
    <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); onSubmit(value); }}>
      <div className="text-xs text-slate-500">Question {answered + 1}</div>
      <h2 className="font-medium">{q.text}</h2>
      {q.type === "single_choice" && q.options.map((o) => (
        <label key={o.value} className="flex items-center gap-2 rounded-md border border-slate-200 p-2 text-sm">
          <input type="radio" name={q.id} checked={value === o.value} onChange={() => setValue(o.value)} /> {o.label}
        </label>
      ))}
      {q.type === "multi_choice" && q.options.map((o) => {
        const arr = value as string[];
        return (
          <label key={o.value} className="flex items-center gap-2 rounded-md border border-slate-200 p-2 text-sm">
            <input type="checkbox" checked={arr.includes(o.value)} onChange={(e) => setValue(e.target.checked ? [...arr, o.value] : arr.filter((v) => v !== o.value))} /> {o.label}
          </label>
        );
      })}
      {q.type === "number" && <input aria-label={q.text} type="number" min={q.min ?? undefined} max={q.max ?? undefined} className={inputClass} value={value as string} onChange={(e) => setValue(e.target.value)} />}
      {q.type === "text" && <textarea aria-label={q.text} className={inputClass} rows={3} value={value as string} onChange={(e) => setValue(e.target.value)} />}
      {error ? <ErrorBox error={error} /> : null}
      <Button variant="primary" className="w-full" type="submit" loading={busy}>Next</Button>
    </form>
  );
}

function StudyLog({ token, today, logs }: { token: string; today: string; logs: Me["recent_logs"] }) {
  const qc = useQueryClient();
  const [date, setDate] = useState(today);
  const [minutes, setMinutes] = useState(45);
  const submit = useMutation({
    mutationFn: () => request("/api/app/study-logs", { method: "POST", token, body: { log_date: date, minutes } }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["student-me"] }),
  });
  return (
    <div className="space-y-2 rounded-md border border-slate-200 p-3">
      <h2 className="font-medium">Daily study log</h2>
      <div className="flex gap-2">
        <input aria-label="Log date" type="date" className={inputClass} value={date} onChange={(e) => setDate(e.target.value)} />
        <input aria-label="Minutes" type="number" min={1} className={`${inputClass} w-24`} value={minutes} onChange={(e) => setMinutes(Number(e.target.value))} />
      </div>
      {submit.error ? <ErrorBox error={submit.error} /> : null}
      {submit.isSuccess && <p className="text-xs text-emerald-700">Logged!</p>}
      <Button variant="primary" className="w-full" loading={submit.isPending} onClick={() => submit.mutate()}>Submit log</Button>
      <ul className="text-xs text-slate-600">{logs.map((l) => <li key={l.log_date}>{l.log_date}: {l.minutes} min</li>)}</ul>
    </div>
  );
}
