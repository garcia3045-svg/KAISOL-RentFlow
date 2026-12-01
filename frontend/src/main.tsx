import { useEffect, useRef, useState } from 'react';
import { createRoot } from 'react-dom/client';
import './style.css';
import { MasterImport } from './MasterImport';
import { AobaReport } from './AobaReport';
import { Legal } from './Legal';
import { Collect } from './Collect';
import { BankImport } from './BankImport';
import { BrandMark, Icon } from './Icons';
import { type Account, post, request, roles } from './api';
import { DocumentSettings, OwnerDocuments, needsPreparation, type Owner } from './OwnerDocuments';
import { PaperEntry, type PaperPayment } from './PaperEntry';
import { PaymentReview, type ReviewCase } from './PaymentReview';
import { Support } from './Support';
import { CaseList, MetricStrip, TaskGroup, caseQueue, inCollectQueue, legalLabels,
  type CaseSummary, type CollectFilter, type CollectQueueRow, type LegalQueue } from './Workspace';
import { isLegal, readRoute, routePosition, writeRoute, type Tab, type WorkspaceRoute } from './workspaceRoute';

type Row = {
  id: string; property_id: string; due_date: string; payment_ids: string[]; property_name: string; room: string; name: string; phone: string;
  expected: number; paid: number; balance: number; unapplied: number; status: string;
};
type Action = 'submit' | 'approve' | 'finalize';
type StatementStatus = 'draft' | 'pending' | 'approved' | 'finalized';
type Audit = { id: number; actor: string; created_at: string };
type Contact = Audit & { contacted: 0 | 1; next_date: string | null; note: string };
type ContactUpdate = { contacted: boolean; next_date?: string | null; note?: string; version?: number };
type Statement = {
  property_id: string; property_name: string; owner_id: string; owner: string; collected: number; fee: number; net: number;
  unapplied: number; status: StatementStatus; revision: string;
  history: (Audit & { previous_status: StatementStatus; status: StatementStatus; reason: string })[];
};
type ImportEntry = {
  id: number; filename: string; created_at: string; row_count: number; status: string; detail: string; source: string; username?: string;
};
type Result = {
  month: string; as_of: string; ledger: Row[]; delinquents: Row[];
  unresolved: { id: string; payer: string; amount: number; reason: string }[];
  review_cases: ReviewCase[]; review_pending: number; excluded_amount: number;
  statements: Statement[]; imports: ImportEntry[];
  contacts: Record<string, Contact[]>; approval_pending: number; daily_collected: number[];
  portfolio: { units: number; owners: number };
  summary: { expected: number; collected: number; unresolved_amount: number; unapplied_amount: number; overdue_count: number };
};

const tabs = {
  home: ['ホーム', '業務メニュー'],
  ledger: ['入金管理', '入金一覧'],
  late: ['滞納者一覧', '滞納者・電話対応'],
  collect: ['滞納・督促管理', 'RentFlow Collect'],
  owner: ['オーナー送金', 'オーナー送金予定'],
  'legal-home': ['売買・契約', 'ホーム'],
  'legal-cases': ['売買案件', '案件'],
  legal: ['契約書類', '書類'],
  'legal-review': ['書類審査', '審査'],
  'legal-settings': ['テンプレート・審査設定', '設定'],
  unknown: ['照合要確認', '照合要確認'],
  imports: ['取り込み履歴', 'CSV取り込み履歴'],
  'aoba-report': ['業務削減レポート', '計測'],
  audit: ['操作・認証履歴', '監査履歴'],
  settings: ['管理会社設定', '明細書・収支設定'],
} as const;
const rentalNav = [
  { id: 'home', label: 'ホーム', icon: 'home' },
  { id: 'ledger', label: '入金', icon: 'ledger' },
  { id: 'collect', label: '督促', icon: 'phone' },
  { id: 'owner', label: '送金', icon: 'owner' },
] as const;
const salesNav = [
  { id: 'legal-home', label: 'ホーム', icon: 'home' },
  { id: 'legal-cases', label: '案件', icon: 'cases' },
  { id: 'legal', label: '書類', icon: 'ledger' },
  { id: 'legal-review', label: '審査', icon: 'review' },
] as const;
type LedgerTab = 'ledger' | 'late';

const labels = { paid: '入金済', unpaid: '未入金', partial: '一部入金', overpaid: '過入金' };
const paymentStatus = (row: Row): keyof typeof labels =>
  row.unapplied > 0 ? 'overpaid' : row.balance === 0 ? 'paid' : row.paid === 0 ? 'unpaid' : 'partial';
const importLabels: Record<string, string> = { accepted: '登録済', duplicate: '登録済みの取引', rejected: '受付不可' };
const statusLabels: Record<StatementStatus, string> = {
  draft: '下書き', pending: '確認待ち', approved: '承認済み', finalized: '確定済み',
};
const actorLabels: Record<string, string> = {
  'demo-accounting': 'デモ経理担当', 'demo-reviewer': 'デモ承認担当', system: '自動更新',
};
const actionByStatus = { draft: 'submit', pending: 'approve', approved: 'finalize' } as const;
const actionLabels = { submit: '確認へ回す', approve: '承認', finalize: '確定' };
const jst = (date: string) => new Date(date).toLocaleString('ja-JP', { timeZone: 'Asia/Tokyo' });
const yen = (amount: number) => '¥' + amount.toLocaleString('ja-JP');

function download(name: string, rows: (string | number)[][]) {
  const csv = rows.map(row => row.map(value => {
    let text = String(value);
    if (typeof value === 'string' && (/^[=+@\-\t\r\n]/.test(text) || /^[=+@\-]/.test(text.normalize('NFKC').trimStart()))) text = "'" + text;
    return '"' + text.replace(/"/g, '""') + '"';
  }).join(',')).join('\r\n');
  const url = URL.createObjectURL(new Blob(['\ufeff', csv], { type: 'text/csv;charset=utf-8' }));
  const link = document.createElement('a');
  link.href = url;
  link.download = name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function RentalOverview({ data, go }: { data: Result; go: (tab: Tab, filter?: string) => void }) {
  const [sources, setSources] = useState<{ collect: CollectQueueRow[]; owners: Owner[] }>();
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    const options = { signal: controller.signal };
    Promise.all([request<{ rows: CollectQueueRow[] }>(`/api/collect/${data.month}`, options),
      request<Owner[]>(`/api/months/${data.month}/owner-documents`, options)])
      .then(([collect, owners]) => setSources({ collect: collect.rows, owners }))
      .catch(() => { if (!controller.signal.aborted) setFailed(true); });
    return () => controller.abort();
  }, [data.month]);
  const { expected, collected } = data.summary;
  const rate = expected ? Math.min(100, collected / expected * 100) : 0;
  const count = (filter: CollectFilter) => sources?.collect.filter(row => inCollectQueue(row, filter)).length;
  return <>
    <section className="overview-summary panel" aria-label="月次集計">
      <div className="summary-heading"><h2>入金状況</h2><small>基準日 {data.as_of}</small></div>
      <MetricStrip items={[
        ['請求総額', yen(expected)], ['入金済み総額', yen(collected)],
        ['未収総額', yen(data.ledger.reduce((sum, row) => sum + row.balance, 0))],
        ['入金済み戸数', `${data.ledger.filter(row => row.balance === 0).length} / ${data.ledger.length} 戸`],
      ]} />
      <div className="payment-progress"><label htmlFor="collection-rate">入金率</label>
        <progress id="collection-rate" value={rate} max={100} /><strong>{rate.toFixed(1)}%</strong></div>
    </section>
    <h2 className="queue-heading">対応が必要な業務</h2>
    {failed && <p role="alert" className="error">督促・明細書の件数を取得できませんでした。個別の画面から確認できます。</p>}
    <div className="queue-grid">
      <TaskGroup title="入金" tasks={[{ title: '未照合の入金', count: data.review_pending,
        select: () => go('unknown', 'pending') }]} />
      <TaskGroup title="督促" tasks={[
        { title: 'SMS督促待ち', count: count('sms-wait'), select: () => go('collect', 'sms-wait') },
        { title: '督促状作成待ち', count: count('letter-wait'), select: () => go('collect', 'letter-wait') },
        { title: '電話・個別対応待ち', count: count('manual-wait'), select: () => go('collect', 'manual-wait') },
      ]} />
      <TaskGroup title="送金" tasks={[
        { title: '送金の確認待ち（申請前）', count: data.statements.filter(row => row.status === 'draft').length, select: () => go('owner', 'draft') },
        { title: '送金の承認待ち', count: data.approval_pending, select: () => go('owner', 'pending') },
        { title: '明細書の発行・送付準備待ち', count: sources?.owners.filter(needsPreparation).length, select: () => go('owner', 'waiting') },
      ]} />
    </div>
  </>;
}

function SalesHub({ tab, filter, month, go }: {
  tab: Tab; filter?: string; month: string; go: (tab: Tab, filter?: string, id?: number) => void;
}) {
  const [rows, setRows] = useState<CaseSummary[]>();
  const [error, setError] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    request<CaseSummary[]>('/api/legal/work-queue', { signal: controller.signal }).then(setRows)
      .catch(() => { if (!controller.signal.aborted) setError(true); });
    return () => controller.abort();
  }, []);
  if (error) return <p className="error" role="alert">案件を取得できませんでした。</p>;
  if (!rows) return <p className="loading" role="status">案件を取得中…</p>;
  const queue = Object.keys(legalLabels).find(key => key === filter) as LegalQueue | undefined;
  const pick = (id: number) => go(tab === 'legal-review' || tab === 'legal' ? tab : 'legal-cases', queue, id);
  if (tab !== 'legal-home') return <CaseList rows={rows} month={month} select={pick} queue={queue} />;
  const active = rows.filter(row => row.progress !== '完了');
  const tasks = (Object.keys(legalLabels) as LegalQueue[]).map(key => ({
    title: legalLabels[key], count: active.filter(row => caseQueue(row, month).includes(key)).length,
    select: () => go(key === 'review' || key === 'finalize' ? 'legal-review' : 'legal-cases', key),
  }));
  return <>
    <section className="overview-summary panel" aria-label="売買案件の進捗">
      <h2>売買案件の進捗</h2>
      <MetricStrip items={[
        ['進行中の売買案件', active.length + '件'],
        ['対象月の契約予定', active.filter(row => row.contract_date?.startsWith(month)).length + '件'],
        ['対応が必要な案件', active.filter(row => caseQueue(row, month).some(key => key !== 'schedule')).length + '件'],
      ]} />
    </section>
    <h2 className="queue-heading">対応が必要な業務</h2>
    <div className="queue-grid sales-queues">
      <TaskGroup title="書類・審査" tasks={tasks.slice(0, 4)} />
      <TaskGroup title="スケジュール" tasks={tasks.slice(4)} />
    </div>
    <CaseList rows={active} month={month} select={pick} />
  </>;
}

function Ledger({ data, tab, busy, unfinished, onDirty, onContact }: {
  data: Result; tab: LedgerTab; busy: boolean; unfinished: boolean; onDirty: (dirty: boolean) => void; onContact: (id: string, update: ContactUpdate) => Promise<boolean>;
}) {
  const [search, setSearch] = useState('');
  const [page, setPage] = useState(1);
  const [filter, setFilter] = useState('all');
  const [contact, setContact] = useState(unfinished ? 'open' : 'all');
  const [sort, setSort] = useState('default');
  const [editing, setEditing] = useState<string | null>(null);
  const [contactDraft, setContactDraft] = useState({ note: '', next: '', version: 0 });
  const late = tab === 'late';
  const source = late ? data.delinquents : data.ledger;
  const contacted = (id: string) => Boolean(data.contacts[id]?.[0]?.contacted);
  const normalized = (value: string) => value.normalize('NFKC').replace(/\s/g, '').toLocaleLowerCase('ja');
  const searchTerm = normalized(search);
  const rows = source.filter(row =>
    [row.name, row.property_name, row.room].some(value => normalized(value).includes(searchTerm))
    && (filter === 'all' || paymentStatus(row) === filter)
    && (contact === 'all' || (contact === 'done' ? contacted(row.id) : !contacted(row.id)))
  );
  if (sort === 'balance') rows.sort((a, b) => b.balance - a.balance);
  if (sort === 'paid') rows.sort((a, b) => b.paid - a.paid);
  if (sort === 'name') rows.sort((a, b) => a.name.localeCompare(b.name, 'ja'));
  const size = 20;
  const pages = Math.ceil(rows.length / size);
  const current = Math.min(page, Math.max(1, pages));

  const done = late ? source.filter(row => contacted(row.id)).length : 0;
  return <>
    {late && <section className="operations-metrics" aria-label="滞納集計">
      <article><small>滞納総額</small><strong>{yen(source.reduce((sum, row) => sum + row.balance, 0))}</strong></article>
      <article><small>滞納者数</small><strong>{source.length}人</strong></article>
      <article><small>電話対応未完了</small><strong>{source.length - done}件</strong></article>
      <article><small>電話対応済み</small><strong>{done}件</strong></article>
    </section>}
    <div className="toolbar ledger-toolbar">
      <h2 tabIndex={-1} data-work-heading>{tabs[tab][1]}</h2>
      <div className="actions">
        <input type="search" aria-label="氏名・物件・部屋で検索" placeholder="氏名・物件・部屋で検索" value={search}
          onChange={event => { setSearch(event.target.value); setPage(1); }} />
        <select aria-label="入金状態" value={filter} onChange={event => { setFilter(event.target.value); setPage(1); }}>
          <option value="all">すべての入金状態</option>
          {Object.entries(labels).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
        </select>
        <select aria-label="並び替え" value={sort} onChange={event => { setSort(event.target.value); setPage(1); }}>
          <option value="default">物件・部屋順</option><option value="balance">残高の多い順</option>
          <option value="paid">入金額の多い順</option><option value="name">入居者名順</option>
        </select>
        {late && <select aria-label="電話対応" value={contact} onChange={event => { setContact(event.target.value); setPage(1); }}>
          <option value="all">電話対応すべて</option><option value="open">電話対応未完了</option><option value="done">電話対応済み</option>
        </select>}
        {late && <button onClick={() => download(`delinquents-${data.month}.csv`, [
          ['物件', '部屋', '氏名', '電話', '滞納額', '対応'],
          ...source.map(row => [row.property_name, row.room, row.name, row.phone, row.balance, Boolean(data.contacts[row.id]?.[0]?.contacted) ? '対応済' : '未対応']),
        ])}>CSV出力</button>}
      </div>
    </div>
    {rows.length ? <div className="tablewrap ledger-scroll" tabIndex={0} role="region" aria-label={tabs[tab][1]}>
      <table>
        <thead><tr><th>入居者名</th><th>物件・部屋</th><th>請求額</th><th>入金額</th><th>残高</th><th>対応状況</th>{late && <><th>滞納期間</th><th>電話対応</th></>}</tr></thead>
        <tbody>{rows.slice((current - 1) * size, current * size).map(row => <tr key={row.id}>
          <td><strong>{row.name}</strong>{late && row.phone && <small className="sub">{row.phone}</small>}</td>
          <td>{row.property_name}<small className="sub">{row.room}号室</small></td>
          <td>{yen(row.expected)}</td><td>{yen(row.paid)}</td><td>{yen(row.balance)}</td>
          <td><span className={'status payment-' + paymentStatus(row)}>{labels[paymentStatus(row)]}</span>
            {row.status === 'overdue' && <small className="sub">{contacted(row.id) ? '電話対応済' : '電話対応未完了'}</small>}
            {row.unapplied > 0 && <small className="sub">未充当 {yen(row.unapplied)}</small>}
          </td>
          {late && <td>{Math.round((Date.parse(data.as_of) - Date.parse(row.due_date)) / 86400000)}日
            <small className="sub">期限 {row.due_date}</small></td>}
          {late && <td><label className="check-label"><input type="checkbox" disabled={busy || editing !== null}
            aria-label={`${row.name}の電話対応済み`} checked={contacted(row.id)}
            onChange={event => void onContact(row.id, { contacted: event.target.checked, version: data.contacts[row.id]?.[0]?.id ?? 0 })} /> 対応済</label>
            {data.contacts[row.id]?.[0]?.next_date && <small className="sub">次回 {data.contacts[row.id][0].next_date}</small>}
            {data.contacts[row.id]?.[0]?.note && <small className="sub contact-note">{data.contacts[row.id][0].note}</small>}
            {!busy && editing === null && <button onClick={() => {
              const last = data.contacts[row.id]?.[0];
              setContactDraft({ note: last?.note ?? '', next: last?.next_date ?? '', version: last?.id ?? 0 });
              setEditing(row.id);
            }}>予定・メモ</button>}
            {editing === row.id && <form className="contact-editor" onChange={() => onDirty(true)} onSubmit={async event => {
              event.preventDefault();
              if (await onContact(row.id, { contacted: contacted(row.id), next_date: contactDraft.next || null,
                note: contactDraft.note, version: contactDraft.version })) {
                setEditing(null); onDirty(false);
              }
            }}>
              <label>次回対応予定日<input type="date" value={contactDraft.next}
                onChange={event => setContactDraft({ ...contactDraft, next: event.target.value })} /></label>
              <label>担当者メモ<textarea value={contactDraft.note} maxLength={500}
                onChange={event => setContactDraft({ ...contactDraft, note: event.target.value })} /></label>
              <div className="actions"><button type="button" onClick={() => {
                const last = data.contacts[row.id]?.[0];
                if ((contactDraft.note !== (last?.note ?? '') || contactDraft.next !== (last?.next_date ?? ''))
                    && !window.confirm('未保存の入力を破棄しますか？')) return;
                setEditing(null); onDirty(false);
              }}>閉じる</button><button className="primary" disabled={busy}>保存</button></div>
            </form>}
            {!!data.contacts[row.id]?.length && <details className="audit"><summary>対応履歴</summary>
              <ul>{data.contacts[row.id].map(event => <li key={event.id}>
                {event.contacted ? '対応済み' : '未完了'} · {(actorLabels[event.actor] ?? event.actor)} · {jst(event.created_at)}
                {event.next_date && ` · 次回 ${event.next_date}`}{event.note && ` · ${event.note}`}
              </li>)}</ul>
            </details>}
          </td>}
        </tr>)}</tbody>
      </table>
    </div> : <p className="empty">{search || filter !== 'all' || contact !== 'all' ? '検索条件に一致する契約はありません。' : '対象の契約はありません。'}</p>}
    <div className="pager">
      <span>{rows.length ? `${(current - 1) * size + 1}–${Math.min(current * size, rows.length)} / ` : ''}{rows.length}件</span>
      {pages > 1 && <div className="actions">
        <button disabled={current === 1} onClick={() => setPage(current - 1)}>前へ</button>
        <button disabled={current === pages} onClick={() => setPage(current + 1)}>次へ</button>
      </div>}
    </div>
  </>;
}

function Statements({ data, busy, role, initialStatus, onAction }: {
  data: Result; busy: boolean; initialStatus: StatementStatus | 'all'; role: Account['role']; onAction: (action: Action, rows: Statement[]) => void;
}) {
  const [state, setState] = useState<StatementStatus | 'all'>(initialStatus);
  const [query, setQuery] = useState('');
  const [selection, setSelection] = useState<Record<string, Statement>>({});
  const allowed = (status: StatementStatus) => status !== 'finalized'
    && (role === 'admin' || (status === 'draft' ? role === 'accountant' : role === 'approver'));
  const visible = data.statements.filter(row => (state === 'all' || row.status === state)
    && (row.owner + ' ' + row.property_name).normalize('NFKC').toLowerCase().includes(query.normalize('NFKC').toLowerCase().trim()));
  const eligible = visible.filter(row => allowed(row.status));
  const selected = Object.values(selection);
  const sameStatus = selected.length > 0 && selected.every(row => row.status === selected[0].status);
  const batchAction = sameStatus && selected[0].status !== 'finalized' ? actionByStatus[selected[0].status] : null;
  const stale = selected.some(previous => !data.statements.some(row => row.property_id === previous.property_id
    && row.status === previous.status && row.revision === previous.revision && row.history[0]?.id === previous.history[0]?.id));
  const total = (rows: Statement[]) => rows.reduce((sum, row) => sum + row.net, 0);
  const finalized = data.statements.some(row => row.status === 'finalized');
  const buttonLabels = { submit: '確認申請', approve: '承認', finalize: '確定' };
  function confirm(action: Action, rows: Statement[]) {
    const suffix = action === 'finalize' ? '\n確定後は対象の入金と明細を変更できません。' : '';
    if (window.confirm(`${rows.length}件・送金予定額 ${yen(total(rows))}を${buttonLabels[action]}しますか？${suffix}`)) {
      setSelection({});
      onAction(action, rows);
    }
  }

  return <>
    <section className="operations-metrics statements-metrics" aria-label="送金明細集計">
      <article><small>送金予定総額</small><strong>{yen(total(data.statements))}</strong></article>
      {(Object.entries(statusLabels) as [StatementStatus, string][]).map(([status, label]) =>
        <article key={status}><small>{label}</small><strong>{data.statements.filter(row => row.status === status).length}件</strong></article>)}
    </section>
    <div className="toolbar ledger-toolbar"><h2 tabIndex={-1} data-work-heading>オーナー送金予定</h2><div className="actions">
      <input type="search" placeholder="オーナー名・物件名" aria-label="オーナー名・物件名で検索" value={query} onChange={event => {
        setQuery(event.target.value); setSelection({});
      }} />
      <select aria-label="明細の状態" value={state} onChange={event => {
        setState(event.target.value as StatementStatus | 'all'); setSelection({});
      }}>
        <option value="all">すべての状態</option>
        {Object.entries(statusLabels).map(([key, title]) => <option key={key} value={key}>{title}</option>)}
      </select>
      <button onClick={() => download(`owner-statements-${data.month}.csv`, [
        ['物件', 'オーナー', '回収額', '手数料', '送金予定額', '状態'],
        ...data.statements.map(row => [row.property_name, row.owner, row.collected, row.fee, row.net, statusLabels[row.status]]),
      ])}>一覧CSV</button>
      {finalized && <>
        <a className="button" href={`/api/months/${data.month}/statements.pdf`}>確定済 PDF出力</a>
        <a className="button primary" href={`/api/months/${data.month}/statements.xlsx`}>確定済 Excel出力</a>
      </>}
    </div></div>
    {!finalized && <p>確定後にPDF・Excelを出力できます。</p>}
    {data.unresolved.length > 0 && <p className="warning">
      未照合入金 {data.unresolved.length}件 / {yen(data.summary.unresolved_amount)}（送金集計の対象外）
    </p>}
    {role !== 'viewer' && <div className="approval-toolbar actions">
      <label className="check-label"><input type="checkbox" disabled={busy || !eligible.length}
        checked={!!eligible.length && eligible.every(row => selection[row.property_id])}
        onChange={event => setSelection(event.target.checked ? Object.fromEntries(eligible.map(row => [row.property_id, row])) : {})} />
        表示中の操作可能な明細をすべて選択</label>
      {!!selected.length && <>
        <strong>{selected.length}件 · {yen(total(selected))}</strong>
        <button onClick={() => setSelection({})} disabled={busy}>選択解除</button>
      </>}
      {batchAction && <button className="primary" disabled={busy || stale} onClick={() => confirm(batchAction, selected)}>
        一括{buttonLabels[batchAction]}
      </button>}
      {!!selected.length && !sameStatus && <span className="warning" role="status">同じ状態の明細を選択してください。</span>}
      {stale && <span className="warning" role="status">明細が更新されました。選択し直してください。</span>}
    </div>}
    {!visible.length && <p className="empty">該当する明細はありません。</p>}
    <div className="tablewrap approval-table" tabIndex={0} role="region" aria-label="オーナー送金予定">
      <table role="table">
        <thead role="rowgroup"><tr role="row"><th scope="col">選択</th><th scope="col">物件 / オーナー</th><th scope="col">回収額</th>
          <th scope="col">手数料</th><th scope="col">送金予定額</th><th scope="col">状態・操作</th></tr></thead>
        <tbody role="rowgroup">{visible.map(row => {
          const action = row.status === 'finalized' ? null : actionByStatus[row.status];
          return <tr role="row" key={row.property_id}>
            <td role="cell">{allowed(row.status) ? <input type="checkbox" aria-label={`${row.property_name}を選択`}
              disabled={busy} checked={Boolean(selection[row.property_id])}
              onChange={event => setSelection(previous => {
                const next = { ...previous };
                if (event.target.checked) next[row.property_id] = row;
                else delete next[row.property_id];
                return next;
              })} /> : <small>{row.status === 'finalized' ? '確定済み' : row.status === 'draft' ? '経理の操作待ち' : '承認担当の操作待ち'}</small>}</td>
            <th role="rowheader" scope="row">{row.property_name}<small className="sub">{row.owner}</small></th>
            <td role="cell" data-title="回収額">{yen(row.collected)}</td><td role="cell" data-title="手数料">{yen(row.fee)}</td>
            <td role="cell" data-title="送金予定額"><strong>{yen(row.net)}</strong>
              {row.unapplied > 0 && <small className="sub warning-text">過入金 {yen(row.unapplied)}</small>}
              {row.collected === 0 && <small className="sub warning-text">回収額ゼロ</small>}
            </td>
            <td role="cell"><div className="actions">
              <span className={`status workflow-${row.status}`}>{statusLabels[row.status]}</span>
              {action && allowed(row.status) && <button disabled={busy} aria-label={`${row.property_name}を${actionLabels[action]}`}
                onClick={() => confirm(action, [row])}>{actionLabels[action]}</button>}
            </div>
            <details className="audit"><summary>明細詳細</summary>
              <p>対象月 {data.month} · 手数料 {yen(row.fee)} · 送金予定 {yen(row.net)}</p>
              <ul>{data.ledger.filter(unit => unit.property_id === row.property_id).map(unit =>
                <li key={unit.id}>{unit.room}号室 {unit.name} · 請求 {yen(unit.expected)} · 入金 {yen(unit.paid)} · 残高 {yen(unit.balance)}</li>)}</ul>
            </details>
            {!!row.history.length && <details className="audit"><summary>変更履歴</summary>
              <ul>{row.history.map(event => <li key={event.id}>
                {statusLabels[event.previous_status]} → {statusLabels[event.status]} · {(actorLabels[event.actor] ?? event.actor)} · {jst(event.created_at)}
                {event.reason.includes(':') && `（再承認・${event.reason.startsWith('review:') ? '手動照合' : event.reason.startsWith('finance:') ? '収支・手数料' : '取り込み'} #${event.reason.split(':')[1]}）`}
              </li>)}</ul>
            </details>}</td>
          </tr>;
        })}</tbody>
      </table>
    </div>
  </>;
}

function ImportHistory({ entries }: { entries: ImportEntry[] }) {
  return <>
    <section className="operations-metrics" aria-label="取り込み集計">
      {(['accepted', 'duplicate', 'rejected'] as const).map(status =>
        <article key={status}><small>{importLabels[status]}</small><strong>{entries.filter(entry => entry.status === status).length}件</strong></article>)}
    </section>
    <h2 tabIndex={-1} data-work-heading>CSV取り込み履歴</h2>
    {entries.length ? <div className="tablewrap" tabIndex={0} role="region" aria-label="CSV取り込み履歴">
      <table>
        <thead><tr><th>日時（JST）</th><th>取引元・担当</th><th>取引件数</th><th>結果</th><th>詳細</th></tr></thead>
        <tbody>{entries.map(entry => <tr key={entry.id}>
          <td>{new Date(entry.created_at).toLocaleString('ja-JP', { timeZone: 'Asia/Tokyo' })}</td>
          <td>{entry.filename}<small className="sub">{entry.source === 'paper' ? '手入力' : entry.source === 'xlsx' ? 'Excel' : 'CSV'} {entry.username ?? ''}</small></td><td>{entry.row_count}</td>
          <td><span className={`status ${entry.status === 'accepted' ? 'paid' : 'overpaid'}`}>{importLabels[entry.status]}</span></td>
          <td>{entry.detail || '—'}</td>
        </tr>)}</tbody>
      </table>
    </div> : <p className="empty">この月の取り込み履歴はありません。</p>}
  </>;
}

function ActivityLog() {
  const [rows, setRows] = useState<{ username: string; operation: string; outcome: number; created: number }[]>();
  const [error, setError] = useState('');
  useEffect(() => {
    const controller = new AbortController();
    request<NonNullable<typeof rows>>('/api/auth/activity', { signal: controller.signal }).then(setRows)
      .catch(cause => { if (!controller.signal.aborted) setError(cause.message); });
    return () => controller.abort();
  }, []);
  if (error) return <p role="alert" className="error">{error}</p>;
  if (!rows) return <p role="status" className="loading">履歴を取得中…</p>;
  const labels: Record<string, string> = { login: 'ログイン', logout: 'ログアウト', 200: '成功', 401: '認証失敗', 429: '試行回数制限' };
  return <div className="tablewrap"><table><thead><tr><th>日時</th><th>利用者</th><th>操作</th><th>結果</th></tr></thead>
    <tbody>{rows.map((row, index) => <tr key={index}><td>{new Date(row.created * 1000).toLocaleString('ja-JP', { timeZone: 'Asia/Tokyo' })}</td><td>{row.username}</td>
      <td>{labels[row.operation] ?? row.operation}</td><td>{labels[row.outcome] ?? row.outcome}</td></tr>)}</tbody>
  </table></div>;
}

function Dashboard({ account, signOut }: { account: Account; signOut: () => void }) {
  const canWrite = account.role === 'admin' || account.role === 'accountant';
  const [months, setMonths] = useState<string[]>([]);
  const [realistic, setRealistic] = useState(false);
  const [salesDate, setSalesDate] = useState<string | null>(null);
  const [data, setData] = useState<Result | null>(null);
  const accountKey = account.organization + '.' + account.username;
  const [route, setRoute] = useState(() => readRoute(accountKey));
  const tab = (route.tab === 'settings' || route.tab === 'legal-settings' || route.tab === 'audit') && account.role !== 'admin'
    ? (isLegal(route.tab) ? 'legal-home' : 'home') : route.tab;
  const sales = isLegal(tab);
  const filter = route.filter;
  const ownerView = filter === 'document' || filter === 'waiting' ? 'document' : 'internal';
  const [menu, setMenu] = useState<'account' | 'notifications'>();
  const [reload, setReload] = useState(0);
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [showImport, setShowImport] = useState(false);
  const [showPaper, setShowPaper] = useState(false);
  const [dirty, setDirty] = useState(false);
  const main = useRef<HTMLElement>(null);
  const position = useRef(routePosition());
  const returning = useRef(false);

  function mayLeave() {
    return !dirty || window.confirm('未保存の入力を破棄しますか？');
  }

  function resetForms() {
    setDirty(false); setShowPaper(false); setShowImport(false);
  }

  function move(next: WorkspaceRoute, persist = true) {
    resetForms();
    setError(''); setNotice(''); setMenu(undefined);
    if (persist) writeRoute(next, accountKey);
    position.current = routePosition();
    setRoute(next);
    main.current?.closest('.workspace-content')?.scrollTo({ top: 0 });
  }

  function go(next: Tab, nextFilter?: string, id?: number) {
    if (busy || !mayLeave()) return;
    move({ tab: next, month: data?.month ?? route.month, filter: nextFilter, id });
  }

  useEffect(() => {
    writeRoute({ ...route, tab }, accountKey, true);
  }, []);

  useEffect(() => {
    function onBack() {
      if (returning.current) { returning.current = false; return; }
      const next = readRoute(accountKey);
      if (!mayLeave()) {
        const offset = position.current - routePosition();
        if (offset) {
          returning.current = true;
          history.go(offset);
        } else {
          writeRoute(route, accountKey, true);
        }
        return;
      }
      move(next, false);
      writeRoute(next, accountKey, true);
    }
    function onUnload(event: BeforeUnloadEvent) {
      if (dirty) { event.preventDefault(); event.returnValue = ''; }
    }
    window.addEventListener('popstate', onBack);
    window.addEventListener('beforeunload', onUnload);
    return () => {
      window.removeEventListener('popstate', onBack);
      window.removeEventListener('beforeunload', onUnload);
    };
  }, [dirty, route, accountKey]);

  async function run(operation: () => Promise<void>) {
    setBusy(true);
    setError('');
    setNotice('');
    try {
      await operation();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : '接続に失敗しました。');
    } finally {
      setBusy(false);
    }
  }

  useEffect(() => {
    const controller = new AbortController();
    request<{ months: string[]; sales_date: string | null; realistic: boolean }>('/api/months', { signal: controller.signal })
      .then(catalog => { setMonths(catalog.months); setSalesDate(catalog.sales_date); setRealistic(catalog.realistic); })
      .catch(cause => { if (!controller.signal.aborted) { setError(cause.message); setBusy(false); } });
    return () => controller.abort();
  }, [reload]);

  const selectedMonth = route.month && months.includes(route.month) ? route.month : months[0];
  useEffect(() => {
    if (!selectedMonth) return;
    const controller = new AbortController();
    setBusy(true); setError('');
    request<Result>(`/api/months/${selectedMonth}`, { signal: controller.signal })
      .then(setData)
      .catch(cause => { if (!controller.signal.aborted) setError(cause.message); })
      .finally(() => { if (!controller.signal.aborted) setBusy(false); });
    return () => controller.abort();
  }, [selectedMonth, reload]);

  function selectMonth(month: string) {
    if (busy || !mayLeave()) return;
    move({ ...route, month });
  }

  async function importFile(body: FormData, message: string) {
    if (!data) return;
    setNotice('');
    const path = `/api/months/${data.month}`;
    try {
      const updated = await request<Result>(`${path}/imports`, { method: 'POST', body });
      const latest = updated.imports[0];
      setData(updated);
      setNotice(`${message} ${latest?.row_count ?? 0}件 · 取り込み履歴から結果を確認できます。`);
    } catch (cause) {
      const latest = await request<Result>(path).catch(() => null);
      if (latest) setData(latest);
      throw cause;
    }
  }

  async function mutate(endpoint: string, values: object, message: string) {
    if (!data) return false;
    const path = `/api/months/${data.month}`;
    let saved = false;
    await run(async () => {
      try {
        setData(await post<Result>(path + endpoint, values));
        saved = true;
        setNotice(message);
      } catch (cause) {
        const latest = await request<Result>(path).catch(() => null);
        if (latest) setData(latest);
        throw cause;
      }
    });
    return saved;
  }

  const paymentTab = ['ledger', 'unknown', 'imports'].includes(tab);
  const collectTab = tab === 'collect' || tab === 'late';
  const nav = sales ? salesNav : rentalNav;
  const activeNav = paymentTab ? 'ledger' : collectTab ? 'collect' : tab;
  const heading = tab === 'home' ? '賃貸管理ダッシュボード' : tab === 'legal-home' ? '売買・契約ダッシュボード' : tabs[tab][0];
  const legalDetail = sales && (route.id || filter === 'new' || tab === 'legal-settings');
  return <div className="workspace-redesign">
    <header className="global-header">
      <div className="global-inner">
        <div className="global-brand"><span className="brandmark"><BrandMark /></span><span>RentFlow<small>KAISOL</small></span></div>
        <div className="workspace-switch" role="group" aria-label="業務切り替え">
          <button aria-pressed={!sales} disabled={busy} onClick={() => { if (sales) go('home'); }}>賃貸管理</button>
          <button aria-pressed={sales} disabled={busy} onClick={() => { if (!sales) go('legal-home'); }}>売買・契約</button>
        </div>
        <div className="global-actions">
          <button className="header-icon" aria-label="通知" aria-expanded={menu === 'notifications'}
            onClick={() => setMenu(menu === 'notifications' ? undefined : 'notifications')}><Icon name="bell" /></button>
          <button className="header-icon account-icon" aria-label="ユーザーメニュー" aria-expanded={menu === 'account'}
            onClick={() => setMenu(menu === 'account' ? undefined : 'account')}><Icon name="user" /></button>
          {menu && <section className="header-popover" aria-label={menu === 'account' ? 'アカウント' : '通知一覧'}>
            {menu === 'account' ? <>
              <strong>{account.username}</strong><small>{account.organization} · {roles[account.role]}</small>
              {account.role === 'admin' && <>
                <button onClick={() => go('settings')}>管理会社設定・データ交換</button>
                <button onClick={() => go('audit')}>操作・認証履歴</button>
                <button onClick={() => go('legal-settings')}>テンプレート・審査設定</button>
              </>}
              {realistic && <button onClick={() => go('aoba-report')}>青葉デモ · 計測とレポート</button>}
              <button onClick={() => go('imports')}>取り込み・監査履歴</button>
              <button disabled={busy} onClick={() => { if (mayLeave()) signOut(); }}>ログアウト</button>
            </> : <><strong>通知</strong>
              <small>現在の対応状況は業務ホームで確認できます。</small>
              <button disabled={busy} onClick={() => go(sales ? 'legal-home' : 'home')}>対応業務を見る</button></>}
          </section>}
        </div>
      </div>
      <nav className="primary-nav" aria-label={sales ? '売買・契約' : '賃貸管理'}>
        {nav.map(item => <button key={item.id} aria-current={item.id === activeNav ? 'page' : undefined}
          disabled={busy} onClick={() => go(item.id)}><Icon name={item.icon} />{item.label}</button>)}
      </nav>
    </header>
    <main ref={main}>
      <div className="page-heading">
        <div>{salesDate && <p className="sales-label">{realistic ? '株式会社青葉不動産 · 架空営業デモ' : '営業デモ · 架空データ'}</p>}<h1>{heading}</h1>
          {!sales && data && <small>{data.portfolio.units}戸・オーナー{data.portfolio.owners}名{tab !== 'home' && `　|　基準日 ${data.as_of}`}</small>}
        </div>
        <div className="actions">
          {sales && canWrite && (tab === 'legal-home' || (tab === 'legal-cases' && !legalDetail))
            && <button className="primary" onClick={() => go('legal-cases', 'new')}>新規売買案件</button>}
          {(!sales || !legalDetail) && <label className="month-control">対象月
            <select disabled={busy || !data} value={selectedMonth ?? ''} onChange={event => selectMonth(event.target.value)}>
              {!data && <option value="">—</option>}
              {months.map(month => <option key={month} value={month}>{month.replace('-', '年')}月</option>)}
            </select>
          </label>}
        </div>
      </div>
      {paymentTab && <nav className="context-nav" aria-label="入金の詳細">
        {(['ledger', 'unknown', 'imports'] as const).map(id => <button key={id} aria-current={tab === id ? 'page' : undefined}
          disabled={busy} onClick={() => go(id)}>{tabs[id][0]}</button>)}
      </nav>}
      {collectTab && <nav className="context-nav" aria-label="督促の詳細">
        {(['collect', 'late'] as const).map(id => <button key={id} aria-current={tab === id ? 'page' : undefined}
          disabled={busy} onClick={() => go(id)}>{tabs[id][0]}</button>)}
      </nav>}
      {busy && <p className="loading" role="status">処理中…</p>}
      {notice && <p role="status" className="success">{notice}</p>}
      {error && <p role="alert" className="error">{error}</p>}
      {error && data?.month !== selectedMonth && <button disabled={busy} onClick={() => setReload(value => value + 1)}>再読み込み</button>}
      {data && data.month === selectedMonth && <>
        {tab === 'home' && <RentalOverview key={data.month} data={data} go={go} />}
        {sales && !legalDetail && <SalesHub key={tab + (filter ?? '')} tab={tab} filter={filter} month={data.month} go={go} />}
        {tab === 'ledger' && canWrite && <div className="actions work-actions">
          <button className="primary" disabled={busy} onClick={() => { if (mayLeave()) { resetForms(); setShowImport(true); } }}><Icon name="imports" />銀行明細を取り込む</button>
          <button disabled={busy} onClick={() => { if (!showPaper || mayLeave()) { setDirty(false); setShowPaper(!showPaper); } }} aria-expanded={showPaper}>紙の入金記録を入力</button>
        </div>}
        {showImport && <BankImport key={data.month} month={data.month} sample={Boolean(salesDate)}
          submit={importFile} onDirty={setDirty} close={() => { setDirty(false); setShowImport(false); }} />}
        {tab === 'ledger' && showPaper && canWrite && <PaperEntry key={data.month} month={data.month} busy={busy} onDirty={setDirty}
          submit={(payment: PaperPayment) => mutate('/paper-entries', payment, '手入力の入金を登録しました。')} />}
        {(tab !== 'home' && (!sales || legalDetail)) && <section className="panel work-panel">
          {(tab === 'ledger' || tab === 'late') && <Ledger key={data.month + tab + filter} data={data} tab={tab} unfinished={filter === 'open'} busy={busy || !canWrite} onDirty={setDirty} onContact={(id, update) => mutate('/contacts/' + id, update, '電話対応を記録しました。')} />}
          {legalDetail && <Legal key={tab + route.id + filter} account={account} onDirty={setDirty}
            caseId={route.id} queue={filter} create={filter === 'new'} settingsOnly={tab === 'legal-settings'}
            reviewing={tab === 'legal-review'} factsOnly={tab === 'legal-cases'} onDocument={() => go('legal', filter, route.id)}
            onReview={() => go('legal-review', filter, route.id)} onCloseNew={() => move({ tab: 'legal-cases', month: data.month })}
            onCase={(id, saved) => { if (saved) move({ tab: 'legal-cases', month: data.month, id }); else go(tab, filter, id); }} />}
          {tab === 'collect' && <Collect key={data.month + filter} month={data.month} role={account.role} onDirty={setDirty}
            initialFilter={filter as CollectFilter | undefined} />}
          {tab === 'owner' && <div className="actions owner-tabs" aria-label="送金明細の出力区分">
            {([['internal', '社内管理用一覧'], ['document', 'オーナー向け明細書']] as const).map(([id, label]) =>
              <button key={id} aria-pressed={ownerView === id} disabled={busy}
                onClick={() => { if (ownerView !== id || filter === 'waiting') go('owner', id === 'document' ? id : undefined); }}>{label}</button>)}
          </div>}
          {tab === 'owner' && ownerView === 'document'
            && <OwnerDocuments key={data.month + filter} month={data.month} role={account.role} onDirty={setDirty} waiting={filter === 'waiting'} />}
          {tab === 'owner' && ownerView === 'internal' && <Statements key={data.month + filter} data={data} busy={busy} role={account.role}
            initialStatus={filter === 'draft' || filter === 'pending' ? filter : 'all'}
            onAction={(action, rows) => mutate('/statement-actions', {
              action, revisions: Object.fromEntries(rows.map(row => [row.property_id, row.revision])),
              versions: Object.fromEntries(rows.map(row => [row.property_id, row.history[0]?.id ?? 0])),
            }, `${rows.length} 件の明細を更新しました。`)} />}
          {tab === 'unknown' && <PaymentReview key={data.month + filter} rows={data.review_cases} units={data.ledger}
            pending={data.review_pending} excluded={data.excluded_amount} busy={busy} writable={canWrite} onDirty={setDirty}
            submit={values => mutate('/payment-review', values, '照合結果を保存しました。')} />}
          {tab === 'aoba-report' && realistic && <AobaReport month={data.month} username={account.username} />}
          {tab === 'audit' && account.role === 'admin' && <ActivityLog />}
          {tab === 'imports' && <ImportHistory entries={data.imports} />}
          {tab === 'settings' && account.role === 'admin' && <details className="collect-editor">
            <summary>マスター取り込み・標準ファイル</summary>
            <MasterImport onDirty={setDirty} onChange={() => setReload(value => value + 1)} />
            <p>RentFlowの標準列で出力します。外部APIや専用形式との連携は未接続です。</p>
            <div className="actions">{([['properties', '物件'], ['units', '入居者・部屋'], ['owners', 'オーナー'], ['receivables', '月次請求']] as const)
              .flatMap(([id, label]) => ['csv', 'xlsx'].map(format =>
                <a className="button" key={id + format} href={`/api/exchange/${id}.${format}`}>{label} {format === 'csv' ? 'CSV' : 'Excel'}</a>))}
            </div>
          </details>}
          {tab === 'settings' && account.role === 'admin' && <DocumentSettings key={data.month}
            month={data.month} targets={data.statements} onDirty={setDirty}
            submitRule={rule => mutate('/document-rules', rule, '収支・管理手数料を更新しました。')} />}
          {(tab === 'ledger' || tab === 'owner') && data.summary.unapplied_amount > 0 && <p className="foot">未充当の過入金 {yen(data.summary.unapplied_amount)}（送金集計の対象外）</p>}
          {tab === 'owner' && <p className="foot">試算明細です。実際の送金操作はありません。</p>}
        </section>}
      </>}
    </main>
  </div>;
}

function App() {
  const [account, setAccount] = useState<Account | null>(null);
  const [checking, setChecking] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  useEffect(() => {
    void request<Account>('/api/auth/me').then(setAccount).catch(() => null).finally(() => setChecking(false));
  }, []);

  async function signOut() {
    setError('');
    try {
      await post('/api/auth/logout');
      history.replaceState(null, '', location.pathname);
      setAccount(null);
    } catch (cause) { setError((cause as Error).message); }
  }

  if (checking) return <main><p role="status">セッションを確認中…</p></main>;
  if (account) return <>
    <div className="workspace-content">
    {error && <p role="alert" className="error">{error}</p>}
    {account.role === 'support' ? <main><header><div><h1>KAISOL CS ワークスペース</h1><p>{account.organization} · {account.username}</p></div>
      <button onClick={() => void signOut()}>ログアウト</button></header><p>サポートから管理画面を開けます。</p></main>
      : <Dashboard account={account} signOut={() => void signOut()} />}
    </div>
    <Support key={account.username} account={account} />
  </>;

  return <main className="login-shell">
    <section className="panel login-panel">
      <p className="login-wordmark">KAISOL RentFlow<span>.</span></p>
      <h1>ワークスペースにログイン</h1>
      <p>架空データ専用の開発環境です。</p>
      {error && <p role="alert" className="error">{error}</p>}
      <form className="login-form" onSubmit={async event => {
        event.preventDefault();
        const data = Object.fromEntries(new FormData(event.currentTarget));
        setBusy(true); setError('');
        try { setAccount(await post<Account>('/api/auth/login', data)); }
        catch (cause) { setError((cause as Error).message); }
        finally { setBusy(false); }
      }}>
        <label>ユーザー名<input name="username" autoComplete="username" maxLength={64} required /></label>
        <label>パスワード<input name="password" type="password" autoComplete="current-password" maxLength={256} required /></label>
        <button className="primary" disabled={busy}>ログイン</button>
      </form>
    </section>
  </main>;
}

createRoot(document.getElementById('root')!).render(<App />);
