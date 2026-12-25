import { Brand } from "@/components/layout/brand";

export default function AuthLayout({ children }: LayoutProps<"/">) {
  return (
    <div className="flex min-h-screen flex-col">
      <header className="flex h-16 items-center border-b border-line px-6 md:px-10">
        <Brand href="/login" />
      </header>
      <main className="flex flex-1 items-center justify-center px-6 py-16">{children}</main>
      <footer className="border-t border-line px-6 py-5 text-[11px] text-faint md:px-10">
        Datadensity office proposes. You approve.
      </footer>
    </div>
  );
}
