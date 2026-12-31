import type { Metadata } from "next";

import "./globals.css";

export const metadata: Metadata = { title: "NYSAS", description: "Agenda, missions et assistant de votre organisation." };

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="fr">
      <body>{children}</body>
    </html>
  );
}
