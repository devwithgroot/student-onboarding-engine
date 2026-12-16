import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState, type FormEvent } from "react";
import { Button, ErrorBox, Field, inputClass, Modal } from "../../components/ui";
import { api } from "../../services/api";
import type { EnrollmentDetail } from "../../types/api";
import { normalizePhone, validateEmail, validatePhone } from "../../utils/validation";

export function EditContactsDialog({ open, onClose, enrollmentId, detail }: { open: boolean; onClose: () => void; enrollmentId: number; detail: EnrollmentDetail }) {
  const qc = useQueryClient();
  const initial = {
    parent_phone: detail.parent?.phone ?? "",
    parent_email: detail.parent?.email ?? "",
    student_phone: detail.student.phone ?? "",
  };
  const [form, setForm] = useState(initial);
  const [errors, setErrors] = useState<Record<string, string>>({});
  useEffect(() => {
    if (open) setForm(initial);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  const save = useMutation({
    mutationFn: () => {
      const body: Record<string, string | null> = {};
      if (form.parent_phone !== initial.parent_phone) body.parent_phone = normalizePhone(form.parent_phone);
      if (form.parent_email !== initial.parent_email) body.parent_email = form.parent_email || null;
      if (form.student_phone !== initial.student_phone) body.student_phone = form.student_phone ? normalizePhone(form.student_phone) : null;
      return api.patch(`/api/admin/enrollments/${enrollmentId}/contacts`, body);
    },
    onSuccess: () => {
      qc.invalidateQueries();
      onClose();
    },
  });

  function submit(e: FormEvent) {
    e.preventDefault();
    const errs: Record<string, string> = {};
    const a = validatePhone(form.parent_phone, true);
    if (a) errs.parent_phone = a;
    const b = validateEmail(form.parent_email, false);
    if (b) errs.parent_email = b;
    const c = validatePhone(form.student_phone, false);
    if (c) errs.student_phone = c;
    setErrors(errs);
    if (!Object.keys(errs).length) save.mutate();
  }

  return (
    <Modal
      open={open}
      title="Edit contact details"
      onClose={onClose}
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button variant="primary" type="submit" form="contacts" loading={save.isPending}>
            Save
          </Button>
        </>
      }
    >
      <form id="contacts" onSubmit={submit} className="space-y-3" noValidate>
        <p className="text-xs text-slate-500">Queued messages switch to the new address. Use “Retry” on failed messages afterwards.</p>
        <Field label="Parent mobile" htmlFor="c-pp" error={errors.parent_phone}>
          <input id="c-pp" className={inputClass} value={form.parent_phone} onChange={(e) => setForm({ ...form, parent_phone: e.target.value })} />
        </Field>
        <Field label="Parent email" htmlFor="c-pe" error={errors.parent_email}>
          <input id="c-pe" className={inputClass} value={form.parent_email} onChange={(e) => setForm({ ...form, parent_email: e.target.value })} />
        </Field>
        <Field label="Student mobile" htmlFor="c-sp" error={errors.student_phone}>
          <input id="c-sp" className={inputClass} value={form.student_phone} onChange={(e) => setForm({ ...form, student_phone: e.target.value })} />
        </Field>
        {save.error ? <ErrorBox error={save.error} /> : null}
      </form>
    </Modal>
  );
}
