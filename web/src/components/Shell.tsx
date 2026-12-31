"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

import { api, unwrap } from "@/api/client";
import { t } from "@/i18n";
import { useSession } from "@/lib/session";
import { useQuery } from "@/lib/useQuery";

export function Shell({ children }: { children: React.ReactNode }) {
  const { me, membership, setOrganization, logout } = useSession();
  const pathname = usePathname();
  const unread = useQuery(
    () => unwrap(api.GET("/api/v1/notifications", { params: { query: { unread: true } } })).then((page) => page.results.length),
    [pathname],
  );
  const links = [
    ...(membership?.can_use_assistant ? [{ href: "/assistant", label: t.nav.assistant }] : []),
    { href: "/today", label: t.nav.today },
    { href: "/requests", label: t.nav.requests },
    { href: "/agenda", label: t.nav.agenda },
    { href: "/missions", label: t.nav.missions },
    { href: "/organization", label: t.nav.organization },
    { href: "/notifications", label: t.nav.notifications, count: unread.data },
    { href: "/settings", label: t.nav.settings },
  ];
  return (
    <div className="shell">
      <a className="skip" href="#content">
        {t.app.skip}
      </a>
      <header className="sidebar">
        <p className="brand">{t.app.name}</p>
        {me.memberships.length > 1 ? (
          <div className="field">
            <label htmlFor="organization-switch">{t.nav.organizationSwitch}</label>
            <select id="organization-switch" value={membership?.organization_id} onChange={(event) => setOrganization(event.target.value)}>
              {me.memberships.map((m) => (
                <option key={m.organization_id} value={m.organization_id}>
                  {m.organization_name}
                </option>
              ))}
            </select>
          </div>
        ) : (
          <p className="organization">{membership?.organization_name}</p>
        )}
        <nav aria-label={t.nav.label}>
          <ul>
            {links.map((link) => {
              const active = pathname === link.href || pathname.startsWith(`${link.href}/`);
              return (
                <li key={link.href}>
                  <Link href={link.href} aria-current={active ? "page" : undefined}>
                    {link.label}
                    {link.count ? <span className="count">{link.count}</span> : null}
                  </Link>
                </li>
              );
            })}
          </ul>
        </nav>
        <div className="account">
          <p>{me.full_name}</p>
          <p className="small">{membership ? t.role[membership.role] : ""}</p>
          <button type="button" className="button button-ghost" onClick={() => void logout()}>
            {t.nav.logout}
          </button>
        </div>
      </header>
      <main id="content" tabIndex={-1}>
        {children}
      </main>
    </div>
  );
}
