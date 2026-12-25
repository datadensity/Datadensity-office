import type { Metadata } from "next";

export const metadata: Metadata = {
  title: { default: "Employee portal", template: "%s · Employee portal" },
  robots: { index: false, follow: false },
  referrer: "no-referrer",
};

/** The employee portal (D-049): its own sign-in (code + PIN), outside the app. */
export default function PortalLayout({ children }: LayoutProps<"/portal">) {
  return (
    <div className="flex min-h-screen flex-col">
      <main className="mx-auto w-full max-w-3xl flex-1 px-5 py-8 md:py-12">{children}</main>
      <footer className="border-t border-line px-5 py-5 text-center text-[11px] text-faint">
        Employee portal · Datadensity office
      </footer>
    </div>
  );
}
