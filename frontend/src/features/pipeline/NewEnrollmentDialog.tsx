import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useMemo, useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";
import { Button, ErrorBox, Field, inputClass, Modal } from "../../components/ui";
import { api, newIdempotencyKey } from "../../services/api";
import { validatePhone } from "../../utils/validation";

const EMPTY = { student_name: "", student_phone: "", parent_name: "", parent_phone: "", parent_email: "", program: "Alcovia Year Program", cro_id: "", grant_trial: true };

export function NewEnrollmentDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  const qc = useQueryClient();
  const navigate = useNavigate();
  const [form, setForm] = useState(EMPTY);
  const [errors, setErrors] = useState<Record<string, string>>({});
  // One key per dialog opening: a double-click submits the same key and is a server-side no-op.
  const key = useMemo(() => (open ? newIdempotencyKey() : ""), [open]);
  const cros = useQuery({ queryKey: ["cros"], queryFn: () => api.get<{ id: number; name: string }[]>("/api/admin/users?role=cro"), enabled: open });

  const create = useMutation({
    mutationFn: () =>
      api.post<{ enrollment_id: number }>(
        "/api/admin/enrollments",
        {
          ...form,
          student_phone: form.student_phone || null,
          parent_email: form.parent_email || null,
          cro_id: form.cro_id ? Number(form.cro_id) : null,
        },
        { "Idempotency-Key": key },
      ),
    onSuccess: (res) => {
      qc.invalidateQueries();
      setForm(EMPTY);
      onClose();
      navigate(`/students/${res.enrollment_id}`);
    },
  });

  function submit(e: FormEvent) {
    e.preventDefault();
    const errs: Record<string, string> = {};
    if (form.student_name.trim().length < 2) errs.student_name = "Required";
    if (form.parent_name.trim().length < 2) errs.parent_name = "Required";
    const pp = validatePhone(form.parent_phone, true);
    if (pp) errs.parent_phone = pp;
    const sp = validatePhone(form.student_phone, false);
    if (sp) errs.student_phone = sp;
    setErrors(errs);
    if (!Object.keys(errs).length) create.mutate();
  }

  const set = (k: keyof typeof EMPTY) => (e: { target: { value: string } }) => setForm({ ...form, [k]: e.target.value });

  return (
    <Modal
      open={open}
      title="New enrollment"
      onClose={onClose}
      wide
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button variant="primary" type="submit" form="new-enrollment" loading={create.isPending}>
            {form.grant_trial ? "Create & start trial" : "Create lead"}
          </Button>
        </>
      }
    >
      <form id="new-enrollment" onSubmit={submit} className="grid gap-3 sm:grid-cols-2" noValidate>
        <Field label="Student name" htmlFor="sn" error={errors.student_name}>
          <input id="sn" className={inputClass} value={form.student_name} onChange={set("student_name")} />
        </Field>
        <Field label="Student mobile (optional)" htmlFor="sp" error={errors.student_phone} hint="+91…">
          <input id="sp" className={inputClass} value={form.student_phone} onChange={set("student_phone")} />
        </Field>
        <Field label="Parent name" htmlFor="pn" error={errors.parent_name}>
          <input id="pn" className={inputClass} value={form.parent_name} onChange={set("parent_name")} />
        </Field>
        <Field label="Parent mobile" htmlFor="pp" error={errors.parent_phone} hint="+91…">
          <input id="pp" className={inputClass} value={form.parent_phone} onChange={set("parent_phone")} />
        </Field>
        <Field label="Parent email" htmlFor="pe">
          <input id="pe" type="email" className={inputClass} value={form.parent_email} onChange={set("parent_email")} />
        </Field>
        <Field label="Assigned CRO" htmlFor="cro">
          <select id="cro" className={inputClass} value={form.cro_id} onChange={set("cro_id")}>
            <option value="">Unassigned</option>
            {cros.data?.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
          </select>
        </Field>
        <label className="flex items-center gap-2 text-sm sm:col-span-2">
          <input type="checkbox" checked={form.grant_trial} onChange={(e) => setForm({ ...form, grant_trial: e.target.checked })} />
          Grant a trial now (starts onboarding immediately, same as a successful payment)
        </label>
        {create.error ? (
          <div className="sm:col-span-2">
            <ErrorBox error={create.error} />
          </div>
        ) : null}
      </form>
    </Modal>
  );
}
