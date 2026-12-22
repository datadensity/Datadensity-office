import { Suspense } from "react";
import { Sidebar } from "@/components/layout/sidebar";
import { SessionProvider } from "@/components/session/session-provider";
import { Loading } from "@/components/ui/loading";

export default function AppLayout({ children }: LayoutProps<"/">) {
  return (
    // The provider reads the URL (usePathname), which is request-time data on
    // dynamic routes such as /invoices/[id]. It renders <Loading /> until the
    // session is known anyway, so the Suspense fallback is the same screen.
    <Suspense fallback={<Loading />}>
      <SessionProvider>
        <div className="flex min-h-screen flex-col md:flex-row">
          <Sidebar />
          <main className="min-w-0 flex-1">
            <div className="mx-auto w-full max-w-6xl px-6 py-10 md:px-12 md:py-14">{children}</div>
          </main>
        </div>
      </SessionProvider>
    </Suspense>
  );
}
