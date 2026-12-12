/** 导入导出 API 客户端（桌面端管理页使用）。 */
export type ImportAction = 'new' | 'update' | 'duplicate' | 'error';
export type ImportKind = 'roster' | 'cooperation';

export interface PreviewRow {
  line_no: number;
  action: ImportAction;
  message: string | null;
  status: string;
  payload: Record<string, unknown>;
}

export interface PreviewResponse {
  batch_id: string;
  kind: ImportKind;
  status: string;
  counts: { rows: number; new: number; update: number; duplicate: number; error: number };
  rows: PreviewRow[];
}

/** 角色跟后端 AuthzStub 一致：名单导入/导出要运营编辑，合作记录导入要商务编辑。
 *  后端按 kind 判权限（403 时不会建批次），页面这边就按 kind 带对应的角色。 */
const ROLE_BY_KIND: Record<ImportKind, string> = {
  roster: 'ops_editor',
  cooperation: 'biz_editor',
};

function headersFor(kind: ImportKind): HeadersInit {
  return { 'X-Actor': 'ops-demo', 'X-Roles': ROLE_BY_KIND[kind] };
}

export async function previewImport(
  eventId: string,
  kind: ImportKind,
  file: File,
): Promise<PreviewResponse> {
  const res = await fetch(
    `/api/events/${eventId}/imports/${kind}/preview?filename=${encodeURIComponent(file.name)}`,
    { method: 'POST', headers: headersFor(kind), body: await file.arrayBuffer() },
  );
  if (!res.ok) throw new Error(await res.text());
  return (await res.json()) as PreviewResponse;
}

export async function confirmImport(batchId: string, kind: ImportKind) {
  const res = await fetch(`/api/imports/${batchId}/confirm`, {
    method: 'POST',
    headers: headersFor(kind),
  });
  if (!res.ok) throw new Error(await res.text());
  return res.json();
}

export async function retryRows(
  batchId: string,
  kind: ImportKind,
  rows: Array<{ line_no: number; [key: string]: unknown }>,
) {
  const res = await fetch(`/api/imports/${batchId}/retry`, {
    method: 'POST',
    headers: { ...headersFor(kind), 'Content-Type': 'application/json' },
    body: JSON.stringify({ rows }),
  });
  if (!res.ok) throw new Error(await res.text());
  return res.json();
}

export async function exportRoster(eventId: string, fmt: 'csv' | 'xlsx'): Promise<Blob> {
  const res = await fetch(`/api/events/${eventId}/exports/roster?fmt=${fmt}`, {
    headers: headersFor('roster'),
  });
  if (!res.ok) throw new Error(await res.text());
  return res.blob();
}
