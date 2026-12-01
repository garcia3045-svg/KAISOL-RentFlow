import { useEffect, useState } from 'react';
import { inCollectQueue, type CollectFilter } from './Workspace';
import { type Account, post, request } from './api';

type Stage = 'first' | 'again' | 'manual';
type Row = {
  id: string; name: string; property_name: string; room: string; balance: number; past: number;
  status: 'paid' | 'overdue' | 'current'; route: 'sms' | 'letter' | 'manual'; handled: boolean;
  numbers: string[]; classified: { kind: string; number: string }[]; address: string; issues: string[];
  letters: { state: string; generated_token: string } | null;
  sms: { stage: Stage; result: string; created_at: string; message: string }[];
};
type Status = { rows: Row[]; as_of: string; stages: Record<Stage, string>; history: { id: number; unit_id: string; action: string; actor: string; created_at: string }[] };
type Settings = { deadline_month: string; deadline: string; bank: string; sms: Record<Stage, string>; letter: Record<Stage, string> };
type SMSPreview = { items: { id: string; name: string; number: string; length: number; segments: number; message: string }[]; token: string };
type Letter = { id: string; title: string; lines: string[]; token: string };
const phoneNames: Record<string, string> = { mobile: '携帯電話', landline: '固定電話', other: 'その他', missing: '未登録', unknown: '判定不能' };
const routes = { sms: 'SMS対象', letter: '郵送対象', manual: '個別対応対象' };
const labels: Record<string, string> = {
  generated: '生成済み', printed: '印刷済み', mailed: '郵送済み（担当者記録）', mock_failed: '模擬失敗',
  mock_delivered: '模擬配信完了', contact: '連絡先更新', settings: '設定変更',
};
const yen = (amount: number) => '¥' + amount.toLocaleString('ja-JP');
const local = (value: string) => new Date(value.replace(' ', 'T') + 'Z').toLocaleString('ja-JP', { timeZone: 'Asia/Tokyo' });

export async function saveAttachment(path: string, method = 'POST') {
  const response = await fetch(path, { method, headers: { 'X-RentFlow-Request': '1' } });
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new Error(body?.detail ?? '出力できませんでした。');
  }
  const url = URL.createObjectURL(await response.blob());
  const link = document.createElement('a');
  link.href = url;
  link.download = response.headers.get('Content-Disposition')?.match(/filename="([^"]+)"/)?.[1] ?? 'rentflow';
  link.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function Collect({ month, role, onDirty, initialFilter = 'overdue' }: { initialFilter?: CollectFilter; month: string; role: Account['role']; onDirty: (value: boolean) => void }) {
  const [data, setData] = useState<Status | null>(null);
  const [settings, setSettings] = useState<Settings | null>(null);
  const [query, setQuery] = useState('');
  const [filter, setFilter] = useState<string>(initialFilter);
  const [stage, setStage] = useState<Stage>('first');
  const [selected, setSelected] = useState<string[]>([]);
  const [sms, setSMS] = useState<{ preview: SMSPreview; targets: string[] | null } | null>(null);
  const [letter, setLetter] = useState<Letter | null>(null);
  const [contact, setContact] = useState<{ id: string; numbers: string; address: string } | null>(null);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [busy, setBusy] = useState(true);
  const root = `/api/collect/${month}`;
  const writer = role === 'admin' || role === 'accountant';
  const overdue = data?.rows.filter(row => row.status === 'overdue') ?? [];
  const visible = (data?.rows ?? []).filter(row =>
    (filter === 'paid' ? row.status === 'paid' : row.status === 'overdue' && (
      inCollectQueue(row, filter as CollectFilter, stage) || filter === row.route || (filter === 'open' && !row.handled) || (filter === 'done' && row.handled)))
    && (row.name + row.property_name + row.room).replace(/\s/g, '').includes(query.trim().replace(/\s/g, '')));
  const maySMS = (row: Row) => row.route === 'sms' && row.status === 'overdue' && !row.sms.some(item => item.stage === stage);
  const mayPrint = (row: Row) => row.route === 'letter' && row.status === 'overdue' && !row.issues.length;

  async function refresh() { setData(await request<Status>(root)); }
  async function run(operation: () => Promise<void>) {
    setBusy(true); setError(''); setNotice('');
    try { await operation(); } catch (cause) { setError((cause as Error).message); }
    finally { setBusy(false); }
  }
  useEffect(() => { void run(refresh); }, [root]);
  function startSMS(targets: string[] | null) {
    setLetter(null);
    void run(async () => setSMS({ preview: await post<SMSPreview>(root + '/sms/preview', { stage, targets }), targets }));
  }
  function documentPath(extension: string) {
    const params = new URLSearchParams({ stage });
    selected.forEach(id => params.append('unit', id));
    return `${root}/batch/${extension}.zip?${params}`;
  }
  function output(path: string) {
    void run(async () => { await saveAttachment(path); await refresh(); setNotice('書類を生成しました。'); });
  }

  return <section className="collect-workspace">
    <h2 tabIndex={-1} data-work-heading>RentFlow Collect</h2>
    <p className="warning">デモ専用 · SMSは模擬配信です。郵送・外部通知は実行しません。</p>
    {error && <p role="alert" className="error">{error}</p>}
    {notice && <p role="status" className="success">{notice}</p>}
    {busy && <p role="status" className="loading">督促状況を確認中…</p>}
    <section className="operations-metrics" aria-label="督促状況">
      {[
        ['当月滞納者', overdue.length + '人'], ['当月未収額', yen(overdue.reduce((sum, row) => sum + row.balance, 0))],
        ['過去月未収額', yen((data?.rows ?? []).reduce((sum, row) => sum + row.past, 0))],
        ...Object.entries(routes).map(([key, label]) => [label, overdue.filter(row => row.route === key).length + '件']),
        ['未対応', overdue.filter(row => !row.handled).length + '件'], ['対応済み', overdue.filter(row => row.handled).length + '件'],
        ['入金確認済み', (data?.rows.filter(row => row.status === 'paid').length ?? 0) + '件'],
      ].map(([label, value]) => <article key={label}><small>{label}</small><strong>{value}</strong></article>)}
    </section>
    {role === 'admin' && <details className="collect-editor">
      <summary>督促テンプレート・支払案内</summary>
      {!settings && <button disabled={busy} onClick={() => void run(async () => {
        const result = await request<Settings>('/api/collect/settings');
        setSettings(result);
      })}>設定を開く</button>}
      {settings && <form className="owner-settings-form" onChange={() => onDirty(true)} onSubmit={event => {
        event.preventDefault();
        void run(async () => {
          setSettings(await post<Settings>('/api/collect/settings', settings));
          onDirty(false); setSMS(null); setLetter(null); await refresh(); setNotice('督促設定を保存しました。');
        });
      }}>
        <div className="operation-fields">
          <label>適用月<input required type="month" value={settings.deadline_month}
            onChange={event => setSettings({ ...settings, deadline_month: event.target.value })} /></label>
          <label>支払期限<input required type="date" value={settings.deadline}
            onChange={event => setSettings({ ...settings, deadline: event.target.value })} /></label>
          <label>確認済み振込先案内<input required maxLength={300} value={settings.bank}
            onChange={event => setSettings({ ...settings, bank: event.target.value })} /></label>
        </div>
        <p>SMS差し込み項目：{'{name} / {month} / {balance}'}</p>
        {(Object.keys(settings.sms) as Stage[]).map(key => <div className="operation-fields" key={key}>
          <label>SMS · {data?.stages[key]}<textarea required maxLength={350} value={settings.sms[key]}
            onChange={event => setSettings({ ...settings, sms: { ...settings.sms, [key]: event.target.value } })} /></label>
          <label>督促状 · {data?.stages[key]}<textarea required maxLength={500} value={settings.letter[key]}
            onChange={event => setSettings({ ...settings, letter: { ...settings.letter, [key]: event.target.value } })} /></label>
        </div>)}
        <button className="primary" disabled={busy}>督促設定を保存</button>
      </form>}
    </details>}
    <div className="toolbar ledger-toolbar"><div className="actions">
      <input type="search" aria-label="督促対象を検索" placeholder="氏名・物件・部屋" value={query} onChange={event => setQuery(event.target.value)} />
      <select aria-label="督促対象" value={filter} onChange={event => { setFilter(event.target.value); setSelected([]); }}>
        <option value="sms-wait">SMS督促待ち</option><option value="letter-wait">督促状作成待ち</option><option value="manual-wait">個別対応待ち</option>
        <option value="overdue">当月滞納者</option>{Object.entries(routes).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
        <option value="open">未対応</option><option value="done">対応済み</option><option value="paid">入金確認済み</option>
      </select>
      <select aria-label="督促段階" value={stage} onChange={event => {
        setStage(event.target.value as Stage); setSMS(null); setLetter(null);
      }}>{Object.entries(data?.stages ?? {}).map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select>
    </div></div>
    {writer && <div className="actions collect-actions">
      <button disabled={busy} onClick={() => startSMS(null)}>全対象のSMSプレビュー</button>
      <button disabled={busy || !selected.length || !selected.every(id => visible.some(row => row.id === id && maySMS(row)))}
        onClick={() => startSMS(selected)}>選択したSMSをプレビュー</button>
      <button disabled={busy} onClick={() => output(documentPath('pdf'))}>{selected.length ? '選択分' : '全発行可能'} PDF ZIP</button>
      <button disabled={busy} onClick={() => output(documentPath('docx'))}>{selected.length ? '選択分' : '全発行可能'} Word ZIP</button>
      <button disabled={busy} onClick={() => output(`${root}/combined.pdf?stage=${stage}`)}>印刷用 結合PDF</button>
      <a className="button" href={root + '/addresses.csv'}>宛名・封筒データ CSV</a>
    </div>}
    {sms && <section className="collect-editor" aria-label="SMS模擬送信プレビュー">
      <h3>SMS模擬送信プレビュー · {sms.preview.items.length}件</h3>
      {sms.preview.items.map(item => <article key={item.id}><strong>{item.name} · {item.number}</strong>
        <small> · {item.length}文字 / 想定 {item.segments}通</small><p>{item.message}</p></article>)}
      <div className="actions"><button onClick={() => setSMS(null)}>プレビューを閉じる</button>
        <button className="primary" disabled={busy} onClick={() => void run(async () => {
          const result = await post<{ items: { result: string }[] }>(root + '/sms/mock', {
            stage, targets: sms.targets, token: sms.preview.token,
          });
          const failures = result.items.filter(item => item.result === 'mock_failed').length;
          setSMS(null); await refresh(); setNotice(`模擬処理 ${result.items.length}件 · 模擬失敗 ${failures}件`);
        })}>確認して模擬送信</button></div>
    </section>}
    {letter && <section className="collect-editor" aria-label="督促状プレビュー">
      <h3>{letter.title}</h3>
      {letter.lines.map((line, index) => <p key={index}>{line}</p>)}
      <div className="actions"><button onClick={() => setLetter(null)}>プレビューを閉じる</button>
        {['pdf', 'docx'].map(extension => <button key={extension} disabled={busy}
          onClick={() => output(`${root}/letters/${encodeURIComponent(letter.id)}/download.${extension}?stage=${stage}&token=${letter.token}`)}>
          個別{extension === 'pdf' ? 'PDF' : 'Word'}</button>)}</div>
    </section>}
    {contact && <form className="owner-settings-form" onChange={() => onDirty(true)} onSubmit={event => {
      event.preventDefault(); void run(async () => {
        await post(`${root}/contacts/${encodeURIComponent(contact.id)}`, {
          numbers: contact.numbers.split('\n').map(value => value.trim()).filter(Boolean), address: contact.address,
        });
        setContact(null); setLetter(null); setSMS(null); onDirty(false); await refresh(); setNotice('連絡先を確認・保存しました。');
      });
    }}>
      <h3>連絡先の確認・修正</h3>
      <label>電話番号（1行に1件）<textarea value={contact.numbers} onChange={event => setContact({ ...contact, numbers: event.target.value })} /></label>
      <label>郵送先住所<input maxLength={250} value={contact.address} onChange={event => setContact({ ...contact, address: event.target.value })} /></label>
      <button className="primary" disabled={busy}>連絡先を保存</button>
    </form>}
    <div className="tablewrap" role="region" aria-label="督促対象一覧" tabIndex={0}>
      <table><thead><tr><th>選択</th><th>入居者・物件</th><th>当月 / 過去月</th><th>連絡先・状況</th><th>操作</th></tr></thead>
        <tbody>{visible.map(row => <tr key={row.id}>
          <td>{writer && (maySMS(row) || mayPrint(row)) && <input type="checkbox" aria-label={`${row.name} ${row.room}号室を選択`}
            checked={selected.includes(row.id)} onChange={event => setSelected(previous =>
              event.target.checked ? [...previous, row.id] : previous.filter(id => id !== row.id))} />}</td>
          <td><strong>{row.name}</strong><small className="sub">{row.property_name} · {row.room}号室</small></td>
          <td>{yen(row.balance)}<small className="sub">過去 {yen(row.past)}</small></td>
          <td>{row.status === 'paid' ? '入金確認済み' : routes[row.route]}
            <small className="sub">{row.classified.map(p => phoneNames[p.kind]).join(' · ')}</small>
            {!!row.issues.length && <small className="sub warning-text">{row.issues.join(' · ')}</small>}
            {row.letters && <small className="sub">{labels[row.letters.state]}</small>}
            {!!row.sms.length && <details className="audit"><summary>模擬SMS履歴</summary>{row.sms.map(event =>
              <p key={event.stage}>{labels[event.result]} · {local(event.created_at)} JST · {event.message}</p>)}</details>}
          </td><td><div className="actions">
            {writer && row.status === 'overdue' && <button disabled={busy || !!contact} onClick={() => {
              setContact({ id: row.id, numbers: row.numbers.join('\n'), address: row.address });
            }}>連絡先確認</button>}
            {writer && maySMS(row) && <button disabled={busy} onClick={() => startSMS([row.id])}>SMSプレビュー</button>}
            {writer && mayPrint(row) && <button disabled={busy} onClick={() => {
              setSMS(null); void run(async () => setLetter(await request<Letter>(`${root}/letters/${encodeURIComponent(row.id)}/preview?stage=${stage}`)));
            }}>督促状プレビュー</button>}
            {writer && mayPrint(row) && row.letters && row.letters.state !== 'mailed' && <button disabled={busy} onClick={() => {
              const state = row.letters!.state === 'generated' ? 'printed' : 'mailed';
              if (window.confirm('実際に実施した場合のみ、状況を記録してください。記録しますか？')) void run(async () => {
                await post(`${root}/letters/${encodeURIComponent(row.id)}/state`, { state, token: row.letters!.generated_token });
                await refresh(); setNotice('担当者の対応状況を記録しました。');
              });
            }}>{row.letters.state === 'generated' ? '印刷済みと記録' : '郵送済みと記録'}</button>}
          </div></td>
        </tr>)}</tbody></table>
    </div>
    {!visible.length && <p className="empty">表示対象がありません。</p>}
    <details><summary>督促監査履歴</summary><ul>{data?.history.map(event => <li key={event.id}>
      {local(event.created_at)} JST · {labels[event.action] ?? event.action} · {event.actor} · {event.unit_id}
    </li>)}</ul></details>
  </section>;
}
