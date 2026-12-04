import { api } from "../api/client";
import type { ReportOut } from "../api/types";

/** Download a stored report with the user's token and save it under a readable name. */
export async function downloadReport(r: ReportOut) {
  const blob = await api.blob(r.download_url);
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `${r.title.replace(/[^A-Za-z0-9 _-]+/g, "").trim().replace(/\s+/g, "_") || "report"}.${r.format}`;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
