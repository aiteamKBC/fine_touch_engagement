/**
 * Export buttons for business reports and lists (2026-12-18): Excel (XLSX) or CSV of exactly
 * what the screen shows — the same filters and channel are sent, the server applies the same
 * rules and permissions, and the file's Summary sheet reconciles the rows with the figures.
 * The file is in the language of the screen (Arabic workbooks are right-to-left).
 *
 * The download uses the signed-in session (same origin) and is offered to the browser as a file;
 * an error (for example too many records for one file) is shown here, never as a downloaded file.
 */
import { useMutation } from "@tanstack/react-query";
import { FileDown } from "lucide-react";
import { useTranslation } from "react-i18next";

import { Button, ErrorAlert } from "../../components/ui";
import { requestFile } from "../../lib/http";
import type { Query } from "./api";

type ExportFormat = "xlsx" | "csv";

function saveFile(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.rel = "noopener";
  document.body.append(link);
  link.click();
  link.remove();
  // Give the browser time to start the download before the object URL is released.
  setTimeout(() => URL.revokeObjectURL(url), 30_000);
}

export function exportUrl(path: string, params: Query, format: ExportFormat, lang: string) {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === "" || value === false) continue;
    if (key === "page" || key === "page_size") continue;
    search.set(key, String(value));
  }
  search.set("export_format", format);
  search.set("lang", lang === "en" ? "en" : "ar");
  return `${path}?${search.toString()}`;
}

export function ExportButtons({
  path,
  params,
  testId = "export",
}: {
  /** The export endpoint, e.g. `/api/v1/crm/sales/export/`. */
  path: string;
  /** The screen's current filters (channel, dates, statuses, search …). */
  params: Query;
  testId?: string;
}) {
  const { t, i18n } = useTranslation();
  const download = useMutation({
    mutationFn: async (format: ExportFormat) => {
      const file = await requestFile(exportUrl(path, params, format, i18n.language));
      saveFile(file.blob, file.filename);
      return format;
    },
  });
  const busy = download.isPending;
  return (
    <div className="flex flex-col items-end gap-2" data-testid={testId}>
      <div className="flex flex-wrap gap-2" role="group" aria-label={t("exports.label")}>
        {(["xlsx", "csv"] as const).map((format) => (
          <Button
            key={format}
            variant="secondary"
            disabled={busy}
            onClick={() => download.mutate(format)}
            data-testid={`${testId}-${format}`}
          >
            <FileDown aria-hidden className="size-4" />
            {busy && download.variables === format
              ? t("exports.preparing")
              : t(`exports.${format}`)}
          </Button>
        ))}
      </div>
      {download.isError && <ErrorAlert error={download.error} />}
    </div>
  );
}
