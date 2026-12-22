import type { Metadata } from "next";
import { SectionPage } from "@/components/layout/section-page";
import { SettingsView } from "./_components/settings-view";

export const metadata: Metadata = { title: "Settings" };

export default function SettingsPage() {
  return (
    <SectionPage id="settings">
      <SettingsView />
    </SectionPage>
  );
}
