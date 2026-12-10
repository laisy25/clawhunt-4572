/** 导入导出 API 客户端（桌面端管理页使用）。 */
export type ImportAction = 'new' | 'update' | 'duplicate' | 'error';

export interface PreviewRow {
  line_no: number;
  action: ImportAction;
  message: string | null;
  status: string;
  payload: Record<string, unknown>;
}

export interface PreviewResponse {
  batch_id: string;
  kind: 'roster' | 'cooperation';
  status: string;
  counts: { rows: number; new: number; update: number; duplicate: number; error: number };
  rows: PreviewRow[];
}

const headers: HeadersInit = {
  'X-Actor': 'ops-demo',
  'X-Roles': 'ops_editor',
};

export async function previewImport(
  eventId: string,
  kind: 'roster' | 'cooperation',
  file: File,
): Promise<PreviewResponse> {
  const res = await fetch(
    `/api/events/${eventId}/imports/${kind}/preview?filename=${encodeURIComponent(file.name)}`,
    { method: 'POST', headers, body: await file.arrayBuffer() },
  );
  if (!res.ok) throw new Error(await res.text());
  return (await res.json()) as PreviewResponse;
}

export async function confirmImport(batchId: string) {
  const res = await fetch(`/api/imports/${batchId}/confirm`, { method: 'POST', headers });
  if (!res.ok) throw new Error(await res.text());
  return res.json();
}

export async function retryRows(
  batchId: string,
  rows: Array<{ line_no: number; [key: string]: unknown }>,
) {
  const res = await fetch(`/api/imports/${batchId}/retry`, {
    method: 'POST',
    headers: { ...headers, 'Content-Type': 'application/json' },
    body: JSON.stringify({ rows }),
  });
  if (!res.ok) throw new Error(await res.text());
  return res.json();
}

export async function exportRoster(eventId: string, fmt: 'csv' | 'xlsx'): Promise<Blob> {
  const res = await fetch(`/api/events/${eventId}/exports/roster?fmt=${fmt}`, { headers });
  if (!res.ok) throw new Error(await res.text());
  return res.blob();
}
