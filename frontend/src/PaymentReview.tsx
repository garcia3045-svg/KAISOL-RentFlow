import { useState } from 'react';

type Candidate = { id: string; name: string; property_name: string; room: string };
export type ReviewCase = {
  id: string; date: string; payer: string; amount: number; version: number;
  status: 'pending' | 'held' | 'excluded' | 'matched' | 'automatic';
  reason: string | null; unit_id: string | null; tenant: string | null; candidates: string[];
  history: { id: number; disposition: ReviewCase['status']; reason: string; actor: string;
    created_at: string; unit_id: string | null; alias_id: number | null }[];
};

const labels = { pending: '未処理', held: '保留', excluded: '対象外', matched: '手動照合済', automatic: '自動照合済' };
const reasons: Record<string, string> = { unknown: '名義不明', possible_duplicate: '同日・同名義・同額の入金あり', ambiguous: '同一名義・候補複数', future: '基準日より後', out_of_period: '対象月外' };
const yen = (value: number) => new Intl.NumberFormat('ja-JP', { style: 'currency', currency: 'JPY' }).format(value);
const jst = (value: string) => new Date(value).toLocaleString('ja-JP', { timeZone: 'Asia/Tokyo' });

export function PaymentReview({ rows, units, busy, writable, pending, excluded, onDirty, submit }: {
  rows: ReviewCase[]; units: Candidate[]; busy: boolean; writable: boolean; pending: number; excluded: number;
  onDirty: (dirty: boolean) => void; submit: (values: object) => Promise<boolean>;
}) {
  const [filter, setFilter] = useState('pending');
  const [query, setQuery] = useState('');
  const [editing, setEditing] = useState<string | null>(null);
  const [action, setAction] = useState<ReviewCase['status']>('matched');
  const [unit, setUnit] = useState('');
  const [reason, setReason] = useState('');
  const [search, setSearch] = useState('');
  const [alias, setAlias] = useState(false);
  const [reviewing, setReviewing] = useState(false);
  const [version, setVersion] = useState(0);
  const normalize = (value: string) => value.normalize('NFKC').replace(/\s/g, '').toLowerCase();
  const visible = rows.filter(row => (filter === 'all' || row.status === filter)
    && normalize(row.payer + ' ' + row.id + ' ' + (row.tenant ?? '')).includes(normalize(query)));
  const candidates = units.filter(candidate => search.trim()
    ? [candidate.name, candidate.property_name, candidate.room].some(value => normalize(value).includes(normalize(search)))
    : rows.find(row => row.id === editing)?.candidates.includes(candidate.id)
  ).slice(0, 20);
  const selected = units.find(candidate => candidate.id === unit);

  function edit(row: ReviewCase) {
    setEditing(row.id); setAction('matched'); setUnit(row.unit_id ?? ''); setReason('');
    setSearch(''); setAlias(false); setReviewing(false); setVersion(row.version); onDirty(false);
  }

  return <>
    <section className="operations-metrics" aria-label="照合状況">
      <article><small>未処理</small><strong>{pending}件</strong></article>
      <article><small>保留</small><strong>{rows.filter(row => row.status === 'held').length}件</strong></article>
      <article><small>対象外金額</small><strong>{yen(excluded)}</strong></article>
    </section>
    <div className="toolbar ledger-toolbar">
      <h2 tabIndex={-1} data-work-heading>照合要確認</h2>
      <div className="actions">
        <input type="search" aria-label="取引ID・振込名義で検索" placeholder="取引ID・振込名義" value={query} disabled={editing !== null}
          onChange={event => setQuery(event.target.value)} />
        <select aria-label="照合状態" value={filter} disabled={editing !== null} onChange={event => setFilter(event.target.value)}>
          <option value="all">すべての照合状態</option>
          {Object.entries(labels).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
        </select>
      </div>
    </div>
    {!visible.length && <p className="empty">該当する入金はありません。</p>}
    {!!visible.length && <div className="tablewrap" role="region" aria-label="照合要確認">
      <table><thead><tr><th>振込名義・取引ID</th><th>入金日</th><th>金額</th><th>状態・照合先</th><th>確認</th></tr></thead>
        {visible.map(row => <tbody key={row.id}>
          <tr><td><strong>{row.payer}</strong><small className="sub">{row.id}</small></td><td>{row.date}</td>
            <td>{yen(row.amount)}</td><td>{labels[row.status]}{row.tenant && <small className="sub">{row.tenant}</small>}
              {row.reason && reasons[row.reason] && <small className="sub">{reasons[row.reason]}</small>}</td>
            <td>{writable && <button disabled={busy || editing !== null} aria-label={`${row.payer}の照合を確認`}
              onClick={() => edit(row)}>{row.status === 'matched' || row.status === 'automatic' ? '訂正' : '確認する'}</button>}
              {!!row.history.length && <details className="audit"><summary>照合履歴</summary><ul>{row.history.map(event =>
                <li key={event.id}>{labels[event.disposition]} · {event.actor} · {jst(event.created_at)} · {event.reason}
                  {event.unit_id && ` · ${units.find(item => item.id === event.unit_id)?.name ?? event.unit_id}`}
                  {event.alias_id && ' · 登録名義あり'}</li>)}</ul></details>}
            </td></tr>
          {editing === row.id && <tr><td colSpan={5} className="inline-editor">
            {reviewing ? <div>
              <strong>処理内容の確認</strong>
              <p>{row.payer} · {yen(row.amount)} · {labels[action]} {selected && action === 'matched' ? `→ ${selected.name}（${selected.property_name} ${selected.room}号室）` : ''}</p>
              <p>{reason}{alias && action === 'matched' ? ' · 次回以降の振込名義に登録' : ''}</p>
              <div className="actions"><button disabled={busy} onClick={() => setReviewing(false)}>修正する</button>
                <button className="primary" disabled={busy} onClick={async () => {
                  if (await submit({ payment_id: row.id, version, action, unit_id: action === 'matched' ? unit : null,
                    reason, register_alias: action === 'matched' && alias })) {
                    setEditing(null); onDirty(false);
                  }
                }}>処理を保存</button></div>
            </div> : <form onChange={() => onDirty(true)} onSubmit={event => { event.preventDefault(); setReviewing(true); }}>
              <div className="operation-fields">
                <label>処理<select value={action} onChange={event => setAction(event.target.value as ReviewCase['status'])}>
                  <option value="matched">入居者に照合</option><option value="held">保留</option>
                  <option value="excluded">対象外</option><option value="pending">未処理に戻す</option>
                </select></label>
                <label>処理理由<input required maxLength={500} value={reason} onChange={event => setReason(event.target.value)} /></label>
              </div>
              {action === 'matched' && <>
                <label>候補を検索<input type="search" placeholder="氏名・物件・部屋番号" value={search}
                  onChange={event => setSearch(event.target.value)} /></label>
                <div className="actions candidate-list">
                  {candidates.map(candidate => <button type="button" key={candidate.id} aria-pressed={candidate.id === unit}
                    onClick={() => { setUnit(candidate.id); onDirty(true); }}>
                    {candidate.name} · {candidate.property_name} {candidate.room}号室
                  </button>)}
                  {!candidates.length && <small>候補がありません。氏名・物件・部屋番号で検索してください。</small>}
                </div>
                {selected && <p>照合先 {selected.name} · {selected.property_name} {selected.room}号室</p>}
                <label className="check-label"><input type="checkbox" checked={alias} onChange={event => setAlias(event.target.checked)} /> 次回以降の振込名義に登録</label>
              </>}
              <div className="actions"><button type="button" onClick={() => {
                if ((reason || unit !== (row.unit_id ?? '') || alias || search || action !== 'matched') && !window.confirm('未保存の入力を破棄しますか？')) return;
                setEditing(null); onDirty(false);
              }}>閉じる</button>
                <button className="primary" disabled={busy || !reason.trim() || (action === 'matched' && !unit)}>内容を確認</button></div>
            </form>}
          </td></tr>}
        </tbody>)}
      </table>
    </div>}
  </>;
}
