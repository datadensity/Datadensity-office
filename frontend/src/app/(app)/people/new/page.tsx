import type { Metadata } from "next";
import { NewEmployee } from "../_components/new-employee";

export const metadata: Metadata = { title: "Add employee" };

export default function NewEmployeePage() {
  return <NewEmployee />;
}
