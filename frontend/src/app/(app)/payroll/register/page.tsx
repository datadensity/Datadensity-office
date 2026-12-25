import type { Metadata } from "next";
import { TdsRegisterView } from "../_components/tds-register";

export const metadata: Metadata = { title: "TDS register" };

export default function TdsRegisterPage() {
  return <TdsRegisterView />;
}
