"use client";

import { useState } from "react";

import { api, unwrap } from "@/api/client";
import { Alert, Empty, Resource } from "@/components/states";
import { Field, Section } from "@/components/ui";
import { useAction } from "@/components/useAction";
import { t } from "@/i18n";
import { useQuery } from "@/lib/useQuery";

export function Contacts({ organizationId }: { organizationId: string }) {
  const path = { params: { path: { organization_id: organizationId } } };
  const contacts = useQuery(() => unwrap(api.GET("/api/v1/organizations/{organization_id}/contacts", path)), [organizationId]);
  const { run, notice, busy } = useAction(contacts.reload);
  const empty = { name: "", email: "", phone: "" };
  const [form, setForm] = useState(empty);
  const set = (name: keyof typeof form) => (event: React.ChangeEvent<HTMLInputElement>) => setForm({ ...form, [name]: event.target.value });

  return (
    <Section title={t.organization.contacts}>
      <p className="muted">{t.organization.contactsHelp}</p>
      {notice ? <Alert kind={notice.kind}>{notice.text}</Alert> : null}
      <Resource query={contacts}>
        {(page) =>
          page.results.length === 0 ? (
            <Empty>{t.organization.contactsEmpty}</Empty>
          ) : (
            <ul className="list">
              {page.results.map((contact) => (
                <li key={contact.id}>
                  {contact.name} <span className="muted">{[contact.email, contact.phone].filter(Boolean).join(" · ")}</span>
                </li>
              ))}
            </ul>
          )
        }
      </Resource>
      <form
        className="stack"
        style={{ marginTop: "1rem" }}
        onSubmit={(event) => {
          event.preventDefault();
          void run(() => unwrap(api.POST("/api/v1/organizations/{organization_id}/contacts", { ...path, body: form }))).then((ok) => ok && setForm(empty));
        }}
      >
        <div className="grid-2">
          <Field label={t.organization.contactName}>{(props) => <input {...props} type="text" required value={form.name} onChange={set("name")} />}</Field>
          <Field label={t.organization.contactEmail} optional>
            {(props) => <input {...props} type="email" value={form.email} onChange={set("email")} />}
          </Field>
          <Field label={t.organization.contactPhone} optional>
            {(props) => <input {...props} type="text" inputMode="tel" value={form.phone} onChange={set("phone")} />}
          </Field>
        </div>
        <div>
          <button type="submit" className="button button-secondary" disabled={busy}>
            {t.organization.contactAdd}
          </button>
        </div>
      </form>
    </Section>
  );
}
