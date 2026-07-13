import type { AdminFile, AdminKb } from "@/types/admin";

export function formatAdminFileUploadTime(file: AdminFile): string {
  return formatAdminTimestamp(file.uploaded_at ?? file.created_at ?? file.updated_at);
}

export function formatAdminKbCreatedTime(kb: AdminKb): string {
  return formatAdminTimestamp(kb.created_at ?? kb.updated_at);
}

function formatAdminTimestamp(value: string | null | undefined): string {
  if (!value) return "-";

  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;

  const pad = (part: number) => String(part).padStart(2, "0");
  return [
    `${date.getFullYear()}/${pad(date.getMonth() + 1)}/${pad(date.getDate())}`,
    `${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`,
  ].join(" ");
}
