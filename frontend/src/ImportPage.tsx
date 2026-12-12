import { useMemo, useState } from 'react';
import {
  confirmImport,
  exportRoster,
  previewImport,
  retryRows,
  type PreviewResponse,
} from './api';

type Kind = 'roster' | 'cooperation';

const ACTION_LABEL: Record<string, string> = {
  new: '新增',
  update: '更新',
  duplicate: '疑似重复（转人工核对）',
  error: '错误',
};

/** 桌面端导入页面：上传 → 预览（新增/更新/疑似重复/错误）→ 确认导入回执 → 失败行单行重试。 */
export default function ImportPage() {
  const [eventId, setEventId] = useState('');
  const [kind, setKind] = useState<Kind>('roster');
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<PreviewResponse | null>(null);
  const [receipt, setReceipt] = useState<string>('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>('');
  const [retryText, setRetryText] = useState<string>('');

  const counts = preview?.counts;
  const failedRows = useMemo(
    () => preview?.rows.filter((row) => row.action === 'error') ?? [],
    [preview],
  );
  // 重试输入框的示例按本批次真实失败行号生成，不写死某一行的行号。
  const retryPlaceholder = useMemo(() => {
    if (failedRows.length === 0) {
      return '每行一条 JSON，形如 {"line_no":<行号>,"name":"修正后的姓名","registration_status":"confirmed"}';
    }
    return JSON.stringify({
      line_no: failedRows[0].line_no,
      name: '修正后的姓名',
      registration_status: 'confirmed',
    });
  }, [failedRows]);

  async function onPreview() {
    if (!file || !eventId) {
      setError('请填写活动 ID 并选择文件');
      return;
    }
    setBusy(true);
    setError('');
    setReceipt('');
    try {
      setPreview(await previewImport(eventId, kind, file));
    } catch (err) {
      setError(String(err));
    } finally {
      setBusy(false);
    }
  }

  async function onConfirm() {
    if (!preview) return;
    setBusy(true);
    try {
      const data = await confirmImport(preview.batch_id, preview.kind);
      const r = data.result as { success: number; failed: number; skipped: number };
      setReceipt(`导入回执：成功 ${r.success} 行，失败 ${r.failed} 行，跳过 ${r.skipped} 行`);
    } catch (err) {
      setError(String(err));
    } finally {
      setBusy(false);
    }
  }

  async function onRetry() {
    if (!preview) return;
    setBusy(true);
    try {
      // 每行一个 JSON 对象，行号用上面「当前失败行号」里列出的真实行号
      const rows = retryText
        .split('\n')
        .map((line) => line.trim())
        .filter(Boolean)
        .map((line) => JSON.parse(line));
      const data = await retryRows(preview.batch_id, preview.kind, rows);
      const r = data.result as { success: number; failed: number };
      setReceipt(`重试回执：成功 ${r.success} 行，仍失败 ${r.failed} 行`);
    } catch (err) {
      setError(String(err));
    } finally {
      setBusy(false);
    }
  }

  async function onExport(fmt: 'csv' | 'xlsx') {
    if (!eventId) return;
    setBusy(true);
    try {
      const blob = await exportRoster(eventId, fmt);
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = `roster.${fmt}`;
      link.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      setError(`导出被拒绝或失败：${String(err)}`);
    } finally {
      setBusy(false);
    }
  }

  return (
    <main style={{ padding: 24, fontFamily: 'system-ui, sans-serif', maxWidth: 1080 }}>
      <h1>活动管理 · 名单与合作记录导入</h1>
      <p style={{ color: '#666' }}>
        支持 xlsx 与 csv（可直接使用飞书表格导出的文件）。有来源记录号的行按记录号更新；无记录号的同名行只提示、不自动合并。
      </p>

      <section style={{ display: 'flex', gap: 12, flexWrap: 'wrap', alignItems: 'end' }}>
        <label>
          活动 ID
          <br />
          <input
            value={eventId}
            onChange={(e) => setEventId(e.target.value)}
            placeholder="UUID"
            style={{ width: 320, fontFamily: 'ui-monospace, monospace' }}
          />
        </label>
        <label>
          模板
          <br />
          <select value={kind} onChange={(e) => setKind(e.target.value as Kind)}>
            <option value="roster">名单</option>
            <option value="cooperation">合作记录</option>
          </select>
        </label>
        <label>
          文件
          <br />
          <input type="file" accept=".csv,.xlsx" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
        </label>
        <button onClick={onPreview} disabled={busy}>上传并预览</button>
        <button onClick={onConfirm} disabled={busy || !preview}>确认导入</button>
        <button onClick={() => onExport('csv')} disabled={busy || !eventId}>导出名单 csv</button>
        <button onClick={() => onExport('xlsx')} disabled={busy || !eventId}>导出名单 xlsx</button>
      </section>

      {error && <p style={{ color: '#b00020' }}>{error}</p>}
      {receipt && <p style={{ color: '#046b34' }}>{receipt}</p>}

      {counts && (
        <p>
          共 {counts.rows} 行：新增 {counts.new}、更新 {counts.update}、疑似重复 {counts.duplicate}、
          错误 {counts.error}
        </p>
      )}

      {preview && (
        <>
          <table width="100%" cellPadding={6} style={{ borderCollapse: 'collapse', fontSize: 13 }}>
            <thead>
              <tr style={{ background: '#f5f5f5', textAlign: 'left' }}>
                <th>行号</th>
                <th>分类</th>
                <th>姓名 / 机构</th>
                <th>说明</th>
              </tr>
            </thead>
            <tbody>
              {preview.rows.map((row) => (
                <tr key={row.line_no} style={{ borderTop: '1px solid #eee' }}>
                  <td>{row.line_no}</td>
                  <td>{ACTION_LABEL[row.action] ?? row.action}</td>
                  <td>{String(row.payload.name ?? row.payload.org_name ?? '')}</td>
                  <td>{row.message ?? ''}</td>
                </tr>
              ))}
            </tbody>
          </table>

          {failedRows.length > 0 && (
            <section style={{ marginTop: 16 }}>
              <h2>失败行单独重试</h2>
              <p style={{ color: '#666' }}>
                只需贴上修正后的行（JSON，一行一条），不必重传整份文件。当前失败行号：
                {failedRows.map((row) => row.line_no).join('、')}
              </p>
              <textarea
                rows={4}
                style={{ width: '100%' }}
                value={retryText}
                onChange={(e) => setRetryText(e.target.value)}
                placeholder={retryPlaceholder}
              />
              <button onClick={onRetry} disabled={busy || !retryText.trim()}>重试失败行</button>
            </section>
          )}
        </>
      )}
    </main>
  );
}
