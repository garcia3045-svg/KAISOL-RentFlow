import { useEffect, useState } from 'react';
import { post, request } from './api';

type Dataset = 'owners' | 'properties' | 'units';
type Batch = { id: number; dataset: Dataset; filename: string; actor: string; count: number; created: string; cancelled_by: string | null };
type Catalog = { columns: Record<Dataset, Record<string, string>>; optional: string[]; history: Batch[] };
type Preview = { count: number; rows: Record<string, string | number>[]; token: string; can_import: boolean; errors: string[] };
const names = { owners: 'オーナー', properties: '管理物件', units: '入居契約・賃料' };

export function MasterImport({ onDirty, onChange }: { onDirty: (dirty: boolean) => void; onChange: () => void }) {
  const [catalog, setCatalog] = useState<Catalog>();
  const [dataset, setDataset] = useState<Dataset>('owners');
  const [mapping, setMapping] = useState<Record<string, string>>({});
  const [file, setFile] = useState<File>();
  const [preview, setPreview] = useState<Preview>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const reload = async () => setCatalog(await request<Catalog>('/api/master'));
  const clear = () => { setFile(undefined); setPreview(undefined); setMapping({}); onDirty(false); };
  async function run(action: () => Promise<void>) {
    setBusy(true); setError(''); setNotice('');
    try { await action(); } catch (cause) { setError((cause as Error).message); }
    finally { setBusy(false); }
  }
  useEffect(() => { void run(reload); }, []);
  function submit(commit = false) {
    if (!file) return;
    void run(async () => {
      const body = new FormData();
      body.append('file', file);
      body.append('mapping', JSON.stringify(mapping));
      if (!commit) {
        setPreview(undefined);
        setPreview(await request<Preview>(`/api/master/${dataset}/preview`, { method: 'POST', body }));
        return;
      }
      if (!preview?.can_import || !window.confirm(`${preview.count}件の${names[dataset]}を登録しますか？`)) return;
      body.append('token', preview.token);
      await request(`/api/master/${dataset}/commit`, { method: 'POST', body });
      setNotice(`${preview.count}件を登録しました。`); clear(); onChange(); await reload();
    });
  }
  return <section className="owner-settings-form">
    <h2>マスター取り込み</h2>
    <p>オーナー → 管理物件 → 入居契約の順に登録します。青葉デモでは入金を登録する前に取り込みます。</p>
    {error && <p role="alert" className="error">{error}</p>}
    {notice && <p role="status" className="success">{notice}</p>}
    {catalog && <>
      <div className="actions">
        <label>種類 <select aria-label="種類" value={dataset} disabled={busy} onChange={event => {
          if (file && !window.confirm('選択中のファイルを破棄しますか？')) return;
          clear(); setDataset(event.target.value as Dataset);
        }}>{Object.entries(names).map(([key, text]) => <option key={key} value={key}>{text}</option>)}</select></label>
        <label>マスターCSV・Excel <input key={dataset} type="file" accept=".csv,.xlsx" disabled={busy} onChange={event => {
          const next = event.target.files?.[0]; setFile(next); setPreview(undefined); onDirty(Boolean(next)); event.target.value = '';
        }} /></label>{file && <small>{file.name}</small>}
      </div>
      <details><summary>取り込み元の列を指定</summary>
        <p>標準列名と異なる項目だけ、ファイル1行目の列名を指定します。</p>
        <div className="operation-fields">{Object.entries(catalog.columns[dataset]).map(([key, label]) =>
          <label key={key}>{label}<input placeholder={label} disabled={busy} value={mapping[key] ?? ''} onChange={event => {
            const updated = { ...mapping };
            if (event.target.value) updated[key] = event.target.value;
            else delete updated[key];
            setMapping(updated); setPreview(undefined); onDirty(Boolean(file) || Object.keys(updated).length > 0);
          }} /></label>)}</div>
      </details>
      <div className="actions"><button disabled={busy || !file} onClick={() => submit()}>マスタープレビュー</button>
        <button className="primary" disabled={busy || !preview?.can_import} onClick={() => submit(true)}>マスターを登録</button>
        {file && <button disabled={busy} onClick={clear}>ファイルの選択を解除</button>}</div>
      {preview && <div aria-label="マスタープレビュー結果">
        <strong>{preview.count}件 · 先頭20件を表示</strong>
        {preview.errors.length > 0 && <ul className="warning">{preview.errors.map((item, index) => <li key={index}>{item}</li>)}</ul>}
        <div className="tablewrap"><table><thead><tr>{Object.values(catalog.columns[dataset]).map(label => <th key={label}>{label}</th>)}</tr></thead>
          <tbody>{preview.rows.map((row, index) => <tr key={index}>{Object.keys(catalog.columns[dataset]).map(key =>
            <td key={key}>{row[key]}</td>)}</tr>)}</tbody></table></div>
      </div>}
      <details><summary>取り込み・取消履歴</summary>
        {catalog.history.length === 0 && <p>取り込み履歴はありません。</p>}
        <ul>{catalog.history.map(batch => <li key={batch.id}>{names[batch.dataset]} · {batch.filename} · {batch.count}件 · {batch.actor}
          {' · '}{new Date(batch.created.replace(' ', 'T') + 'Z').toLocaleString('ja-JP', { timeZone: 'Asia/Tokyo' })}
          {batch.cancelled_by ? ` · 取消 ${batch.cancelled_by}` : <button disabled={busy} onClick={() => {
            if (window.confirm(`取り込み #${batch.id} を取り消しますか？`)) void run(async () => {
              const result = await post<{ history: Batch[] }>(`/api/master/history/${batch.id}/cancel`);
              setCatalog({ ...catalog, history: result.history }); onChange(); setNotice('取り込みを取り消しました。');
            });
          }}>取り消す</button>}</li>)}</ul>
      </details>
    </>}
  </section>;
}
