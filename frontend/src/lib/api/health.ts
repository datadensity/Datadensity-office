import { apiFetch } from "./client";

export interface Liveness {
  status: "ok";
  service: string;
  version: string;
  environment: string;
}

export const getLiveness = () => apiFetch<Liveness>("/health");
