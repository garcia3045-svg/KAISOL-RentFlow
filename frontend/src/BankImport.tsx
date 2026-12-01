import { useEffect, useRef, useState } from 'react';
import { request } from './api';

type Preview = {
  filename: string; month: string; token: string; total: number; can_import: boolean; locked: string[];
  counts: Record<ImportStatus, number>;
  rows: { id: string; date: string; payer: string; amount: number; status: ImportStatus;
    tenant: string | null; previous_balance: number | null; balance_after: number | null; unapplied_after: number | null; reason: string | null }[];
};
type ImportStatus = 'matched' | 'duplicate' | 'unresolved' | 'mismatch';
const labels: Record<ImportStatus, string> = {
  matched: '照合済', duplicate: '重複', unresolved: '照合不能', mismatch: '金額不一致',
};
const fields = ['取引ID列', '入金日列', '振込名義列', '金額列'];
const explanations: Record<string, string> = { unknown: '名義不明', possible_duplicate: '同日・同名義・同額の入金あり', ambiguous: '候補複数', future: '基準日より後' };
const yen = (amount: number) => '¥' + amount.toLocaleString('ja-JP');

export function BankImport({ month, sample, submit, close, onDirty }: {
  onDirty: (dirty: boolean) => void; month: string; sample: boolean; submit: (body: FormData, message: string) => Promise<void>; close: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [columns, setColumns] = useState(['id', 'date', 'payer', 'amount']);
  const [custom, setCustom] = useState(false);
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => { dialog.current?.showModal(); }, []);
  useEffect(() => { onDirty(Boolean(file || custom)); }, [file, custom, onDirty]);

  function payload(selected: File) {
    const body = new FormData();
    body.set('file', selected);
    if (custom) columns.forEach(column => body.append('column_names', column));
    return body;
  }

  async function inspect(selected: File) {
    setFile(selected); setPreview(null); setBusy(true); setError('');
    try {
      setPreview(await request<Preview>(`/api/months/${month}/import-preview`, {
        method: 'POST', body: payload(selected),
      }));
    } catch (cause) { setError((cause as Error).message); }
    finally { setBusy(false); }
  }

  return <dialog ref={dialog} className="import-dialog" aria-labelledby="bank-title"
    onCancel={event => { event.preventDefault(); if (!busy && ((!file && !custom) || window.confirm('選択したファイルを破棄しますか？'))) close(); }}>
    <div className="toolbar"><div><h2 id="bank-title">銀行明細の取り込み</h2><p>対象月 {month} · CSV / Excel（.xlsx）</p></div>
      <button onClick={() => { if ((!file && !custom) || window.confirm('選択したファイルを破棄しますか？')) close(); }} disabled={busy}>閉じる</button>
    </div>
    <div className="actions">
      <label className="primary file-action">CSV・Excelを選択
        <input type="file" accept=".csv,.xlsx" disabled={busy} onChange={event => {
          const selected = event.target.files?.[0];
          if (selected) void inspect(selected);
          event.target.value = '';
        }} />
      </label>
      {sample && <><a className="button" href={`/api/months/${month}/sample.csv`}>対象月のサンプルCSV</a>
        <a className="button" href={`/api/months/${month}/operations-sample.csv`}>業務検証用CSV</a></>}
    </div>
    <details className="csv-mapping">
      <summary>明細の列名を指定</summary>
      <label><input type="checkbox" checked={custom} disabled={busy}
        onChange={event => { setCustom(event.target.checked); setPreview(null); }} /> 列名を手動で指定する</label>
      {custom && <div className="actions">
        {fields.map((label, index) => <label key={label} className="month-control">{label}
          <input value={columns[index]} maxLength={100} disabled={busy} onChange={event => {
            setColumns(columns.map((name, i) => i === index ? event.target.value : name)); setPreview(null);
          }} />
        </label>)}
      </div>}
      {file && !preview && <button disabled={busy} onClick={() => void inspect(file)}>再プレビュー</button>}
    </details>
    {busy && <p className="loading" role="status">明細を確認中…</p>}
    {error && <p role="alert" className="error">{error}</p>}
    {preview && <>
      <h3>取り込み前の確認</h3>
      <p>{preview.filename} · {preview.total}件{preview.total > preview.rows.length && '（先頭100件を表示）'}</p>
      <div className="preview-counts">
        {Object.entries(preview.counts).map(([value, count]) =>
          <span key={value}>{labels[value as ImportStatus]} <strong>{count}件</strong></span>)}
      </div>
      {!preview.can_import && <p className="warning">
        {preview.counts.duplicate > 0 && '重複した取引IDを除いたファイルを選択してください。'}
        {!!preview.locked.length && `確定済み明細に影響します：${preview.locked.join('、')}`}
      </p>}
      {(preview.counts.mismatch > 0 || preview.counts.unresolved > 0) && <p>
        金額不一致は取り込み後に残額・未充当額が残る明細です。照合不能の明細は要確認一覧に登録されます。
      </p>}
      <div className="tablewrap ledger-scroll" tabIndex={0} role="region" aria-label="取り込みプレビュー">
        <table><thead><tr><th>取引ID・名義</th><th>日付</th><th>金額</th><th>判定</th></tr></thead>
          <tbody>{preview.rows.map(row => <tr key={row.id}><td>{row.payer}<small className="sub">{row.id}</small></td>
            <td>{row.date}</td><td>{yen(row.amount)}</td><td>{labels[row.status]}
            {(row.tenant || row.reason) && <small className="sub">{row.tenant ?? explanations[row.reason!] ?? '要確認'}</small>}
            {row.previous_balance !== null && row.status === 'mismatch' && <small className="sub">残高 {yen(row.previous_balance)} → {yen(row.balance_after ?? 0)}
              {(row.unapplied_after ?? 0) > 0 && ` · 未充当 ${yen(row.unapplied_after ?? 0)}`}</small>}</td>
          </tr>)}</tbody></table>
      </div>
      <div className="actions import-confirm"><button className="primary" disabled={busy || !preview.can_import} onClick={async () => {
        if (!file) return;
        setBusy(true); setError('');
        try {
          const body = payload(file);
          body.set('preview_token', preview.token);
          const counts = Object.entries(preview.counts).filter(([, count]) => count > 0)
            .map(([key, count]) => `${labels[key as ImportStatus]} ${count}件`).join('・');
          await submit(body, `${file.name} を登録しました。 ${counts}`);
          close();
        } catch (cause) { setError((cause as Error).message); setPreview(null); }
        finally { setBusy(false); }
      }}>明細を取り込む</button></div>
    </>}
  </dialog>;
}
