import { useEffect, useState } from 'react';
import { createRoot } from 'react-dom/client';
import './style.css';
import { BankImport } from './BankImport';
import { BrandMark, Icon } from './Icons';
import { type Account, post, request, roles } from './api';
import { PaperEntry, type PaperPayment } from './PaperEntry';
import { Support } from './Support';

type Row = {
  id: string; property_name: string; room: string; name: string; phone: string;
  expected: number; paid: number; balance: number; unapplied: number; status: string;
};
type Action = 'submit' | 'approve' | 'finalize';
type StatementStatus = 'draft' | 'pending' | 'approved' | 'finalized';
type Audit = { id: number; actor: string; created_at: string };
type Contact = Audit & { contacted: 0 | 1 };
type Statement = {
  property_id: string; property_name: string; owner: string; collected: number; fee: number; net: number;
  unapplied: number; status: StatementStatus; revision: string;
  history: (Audit & { previous_status: StatementStatus; status: StatementStatus; reason: string })[];
};
type ImportEntry = {
  id: number; filename: string; created_at: string; row_count: number; status: string; detail: string; source: string; username?: string;
};
type Result = {
  month: string; as_of: string; ledger: Row[]; delinquents: Row[];
  unresolved: { id: string; payer: string; amount: number; reason: string }[];
  statements: Statement[]; imports: ImportEntry[];
  contacts: Record<string, Contact[]>; approval_pending: number; daily_collected: number[];
  portfolio: { units: number; owners: number };
  summary: { expected: number; collected: number; unresolved_amount: number; unapplied_amount: number; overdue_count: number };
};

const tabs = {
  ledger: ['入金管理', '入金一覧'],
  late: ['滞納者一覧', '滞納者・電話対応'],
  owner: ['オーナー送金', 'オーナー送金予定'],
  unknown: ['照合要確認', '照合要確認'],
  imports: ['取り込み履歴', 'CSV取り込み履歴'],
} as const;
type Tab = keyof typeof tabs;
type LedgerTab = 'ledger' | 'late';

const labels = { paid: '入金済', unpaid: '未入金', partial: '一部入金', overpaid: '過入金' };
const paymentStatus = (row: Row): keyof typeof labels =>
  row.unapplied > 0 ? 'overpaid' : row.balance === 0 ? 'paid' : row.paid === 0 ? 'unpaid' : 'partial';
const reviewReasons: Record<string, string> = {
  ambiguous: '候補複数', unknown: '名義不明', future: '基準日より後', out_of_period: '対象月外',
};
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

function Overview({ data, go }: { data: Result; go: (tab: Tab, filtered?: boolean) => void }) {
  const { expected, collected, overdue_count } = data.summary;
  const rate = expected ? collected / expected * 100 : 0;
  const called = (id: string) => Boolean(data.contacts[id]?.[0]?.contacted);
  const tasks = [
    { tab: 'late', icon: 'late', title: '滞納者', count: data.delinquents.length },
    { tab: 'late', icon: 'phone', title: '電話対応未完了', count: data.delinquents.filter(row => !called(row.id)).length, filtered: true },
    { tab: 'unknown', icon: 'unknown', title: '入金照合要確認', count: data.unresolved.length },
    { tab: 'owner', icon: 'owner', title: '承認待ち', count: data.approval_pending, filtered: true },
  ] as const;
  return <>
    <section className="metrics" aria-label="月次集計">
      {[
        ['請求総額', yen(expected)], ['照合済入金', yen(collected)],
        ['滞納残高', yen(data.delinquents.reduce((sum, row) => sum + row.balance, 0))],
        ['滞納件数', overdue_count + '件'],
      ].map(([label, value]) => <article key={label} className={label.startsWith('滞納') ? 'risk' : ''}>
        <small>{label}</small><h2>{value}</h2>
      </article>)}
    </section>
    <div className="payment-progress">
      <label htmlFor="collection-rate">入金率</label>
      <progress id="collection-rate" value={rate} max={100} />
      <strong>{rate.toFixed(1)}%</strong>
    </div>
    <section className="task-grid" aria-label="対応が必要な業務">
      {tasks.map(task => <button className="task-card" key={task.title}
        onClick={() => go(task.tab, 'filtered' in task)}>
        <span className="task-icon"><Icon name={task.icon} /></span>
        <span>{task.title}<strong>{task.count}<small>{task.title === '滞納者' ? '人' : '件'}</small></strong></span>
        <Icon name="arrow" />
      </button>)}
    </section>
  </>;
}

function Ledger({ data, tab, busy, unfinished, onContact }: {
  data: Result; tab: LedgerTab; busy: boolean; unfinished: boolean; onContact: (id: string, contacted: boolean) => void;
}) {
  const [search, setSearch] = useState('');
  const [page, setPage] = useState(1);
  const [filter, setFilter] = useState('all');
  const [contact, setContact] = useState(unfinished ? 'open' : 'all');
  const [sort, setSort] = useState('default');
  const late = tab === 'late';
  const source = late ? data.delinquents : data.ledger;
  const contacted = (id: string) => Boolean(data.contacts[id]?.[0]?.contacted);
  const normalized = (value: string) => value.normalize('NFKC').replace(/\s/g, '').toLocaleLowerCase('ja');
  const searchTerm = normalized(search);
  const rows = source.filter(row =>
    [row.name, row.property_name, row.room].some(value => normalized(value).includes(searchTerm))
    && (filter === 'all' || paymentStatus(row) === filter)
    && (contact !== 'open' || !contacted(row.id))
  );
  if (sort === 'balance') rows.sort((a, b) => b.balance - a.balance);
  if (sort === 'paid') rows.sort((a, b) => b.paid - a.paid);
  if (sort === 'name') rows.sort((a, b) => a.name.localeCompare(b.name, 'ja'));
  const size = 20;
  const pages = Math.ceil(rows.length / size);
  const current = Math.min(page, Math.max(1, pages));

  return <>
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
          <option value="all">電話対応すべて</option><option value="open">電話対応未完了</option>
        </select>}
        {late && <button onClick={() => download(`delinquents-${data.month}.csv`, [
          ['物件', '部屋', '氏名', '電話', '滞納額', '対応'],
          ...source.map(row => [row.property_name, row.room, row.name, row.phone, row.balance, Boolean(data.contacts[row.id]?.[0]?.contacted) ? '対応済' : '未対応']),
        ])}>CSV出力</button>}
      </div>
    </div>
    {rows.length ? <div className="tablewrap ledger-scroll" tabIndex={0} role="region" aria-label={tabs[tab][1]}>
      <table>
        <thead><tr><th>入居者名</th><th>物件・部屋</th><th>請求額</th><th>入金額</th><th>残高</th><th>対応状況</th>{late && <th>電話対応</th>}</tr></thead>
        <tbody>{rows.slice((current - 1) * size, current * size).map(row => <tr key={row.id}>
          <td><strong>{row.name}</strong>{late && row.phone && <small className="sub">{row.phone}</small>}</td>
          <td>{row.property_name}<small className="sub">{row.room}号室</small></td>
          <td>{yen(row.expected)}</td><td>{yen(row.paid)}</td><td>{yen(row.balance)}</td>
          <td><span className={'status payment-' + paymentStatus(row)}>{labels[paymentStatus(row)]}</span>
            {row.status === 'overdue' && <small className="sub">{contacted(row.id) ? '電話対応済' : '電話対応未完了'}</small>}
            {row.unapplied > 0 && <small className="sub">未充当 {yen(row.unapplied)}</small>}
          </td>
          {late && <td><label><input type="checkbox" disabled={busy}
            aria-label={`${row.name}の電話対応済み`} checked={Boolean(data.contacts[row.id]?.[0]?.contacted)}
            onChange={event => onContact(row.id, event.target.checked)} /> 対応済</label>
            {!!data.contacts[row.id]?.length && <details className="audit"><summary>対応履歴</summary>
              <ul>{data.contacts[row.id].map(event => <li key={event.id}>
                {event.contacted ? '対応済み' : '対応済み解除'} · {(actorLabels[event.actor] ?? event.actor)} · {jst(event.created_at)}
              </li>)}</ul>
            </details>}
          </td>}
        </tr>)}</tbody>
      </table>
    </div> : <p className="empty">{search || filter !== 'all' || contact === 'open' ? '検索条件に一致する契約はありません。' : '対象の契約はありません。'}</p>}
    <div className="pager">
      <span>{rows.length ? `${(current - 1) * size + 1}–${Math.min(current * size, rows.length)} / ` : ''}{rows.length}件</span>
      {pages > 1 && <div className="actions">
        <button disabled={current === 1} onClick={() => setPage(current - 1)}>前へ</button>
        <button disabled={current === pages} onClick={() => setPage(current + 1)}>次へ</button>
      </div>}
    </div>
  </>;
}

function Statements({ data, busy, role, pendingOnly, onAction }: {
  data: Result; busy: boolean; pendingOnly: boolean; role: Account['role']; onAction: (action: Action, rows: Statement[]) => void;
}) {
  const [pendingFilter, setPendingFilter] = useState(pendingOnly);
  const canApprove = role === 'admin' || role === 'approver';
  const canSubmit = role === 'admin' || role === 'accountant';
  const [selection, setSelection] = useState<Record<string, string>>({});
  const pending = data.statements.filter(row => row.status === 'pending');
  const selected = pending.filter(row => selection[row.property_id] === row.revision);
  const finalized = data.statements.some(row => row.status === 'finalized');
  return <>
    <div className="toolbar"><h2 tabIndex={-1} data-work-heading>オーナー送金予定</h2><div className="actions">
      <label><input type="checkbox" checked={pendingFilter} onChange={event => setPendingFilter(event.target.checked)} /> 承認待ちのみ</label>
      <button onClick={() => download(`owner-statements-${data.month}.csv`, [
        ['物件', 'オーナー', '回収額', '手数料', '送金予定額', '状態'],
        ...data.statements.map(row => [row.property_name, row.owner, row.collected, row.fee, row.net, statusLabels[row.status]]),
      ])}>一覧CSV</button>
      {finalized && <>
        <a className="button" href={`/api/months/${data.month}/statements.pdf`}>確定済 PDF出力</a>
        <a className="button primary" href={`/api/months/${data.month}/statements.xlsx`}>確定済 Excel出力</a>
      </>}
    </div></div>
    <p>送金予定総額 <strong>{yen(data.statements.reduce((sum, row) => sum + row.net, 0))}</strong>
      {!finalized && ' ・ 確定後にPDF・Excelを出力できます。'}</p>
    {data.unresolved.length > 0 && <p className="warning">
      未照合入金 {data.unresolved.length}件 / {yen(data.summary.unresolved_amount)}（送金集計の対象外）
    </p>}
    {canApprove && <div className="approval-toolbar actions">
      <label><input type="checkbox" disabled={busy || !pending.length}
        checked={!!pending.length && selected.length === pending.length}
        onChange={event => setSelection(event.target.checked
          ? Object.fromEntries(pending.map(row => [row.property_id, row.revision])) : {})} /> 確認待ちをすべて選択</label>
      <button className="primary" disabled={busy || !selected.length} onClick={() => onAction('approve', selected)}>
        選択した {selected.length} 件を一括承認
      </button>
    </div>}
    {pendingFilter && !pending.length && <p className="empty">承認待ちの明細はありません。</p>}
    <div className="tablewrap approval-table" tabIndex={0} role="region" aria-label="オーナー送金予定">
      <table role="table">
        <thead role="rowgroup"><tr role="row"><th scope="col">選択</th><th scope="col">物件 / オーナー</th><th scope="col">回収額</th>
          <th scope="col">手数料</th><th scope="col">送金予定額</th><th scope="col">状態・操作</th></tr></thead>
        <tbody role="rowgroup">{(pendingFilter ? pending : data.statements).map(row => {
          const action = row.status === 'finalized' ? null : actionByStatus[row.status];
          return <tr role="row" key={row.property_id}>
            <td role="cell"><input type="checkbox" aria-label={`${row.property_name}を選択`}
              disabled={!canApprove || busy || row.status !== 'pending'} checked={row.status === 'pending' && selection[row.property_id] === row.revision}
              onChange={event => setSelection({ ...selection, [row.property_id]: event.target.checked ? row.revision : '' })} /></td>
            <th role="rowheader" scope="row">{row.property_name}<small className="sub">{row.owner}</small></th>
            <td role="cell" data-title="回収額">{yen(row.collected)}</td><td role="cell" data-title="手数料">{yen(row.fee)}</td>
            <td role="cell" data-title="送金予定額"><strong>{yen(row.net)}</strong>
              {row.unapplied > 0 && <small className="sub warning-text">過入金 {yen(row.unapplied)}</small>}
              {row.collected === 0 && <small className="sub warning-text">回収額ゼロ</small>}
            </td>
            <td role="cell"><div className="actions">
              <span className={`status workflow-${row.status}`}>{statusLabels[row.status]}</span>
              {action && (action === 'submit' ? canSubmit : canApprove) && <button disabled={busy} aria-label={`${row.property_name}を${actionLabels[action]}`}
                onClick={() => {
                  if (action !== 'finalize' || window.confirm('この明細を確定しますか？ 確定後は対象の入金と明細を変更できません。')) {
                    onAction(action, [row]);
                  }
                }}>{actionLabels[action]}</button>}
            </div>
            {!!row.history.length && <details className="audit"><summary>変更履歴</summary>
              <ul>{row.history.map(event => <li key={event.id}>
                {statusLabels[event.previous_status]} → {statusLabels[event.status]} · {(actorLabels[event.actor] ?? event.actor)} · {jst(event.created_at)}
                {event.reason.startsWith('import:') && `（再承認・取り込み #${event.reason.slice(7)}）`}
              </li>)}</ul>
            </details>}</td>
          </tr>;
        })}</tbody>
      </table>
    </div>
  </>;
}

function Review({ data }: { data: Result }) {
  return <>
    <h2 tabIndex={-1} data-work-heading>照合要確認</h2>
    <p>要確認の入金 <strong>{yen(data.summary.unresolved_amount)}</strong></p>
    {data.unresolved.length ? <div className="tablewrap" tabIndex={0} role="region" aria-label="照合要確認">
      <table>
        <thead><tr><th>取引ID</th><th>振込名義</th><th>金額</th><th>理由</th></tr></thead>
        <tbody>{data.unresolved.map(row => <tr key={row.id}>
          <td>{row.id}</td><td>{row.payer}</td><td>{yen(row.amount)}</td><td>{reviewReasons[row.reason]}</td>
        </tr>)}</tbody>
      </table>
    </div> : <p className="empty">要確認の入金はありません。</p>}
  </>;
}

function ImportHistory({ entries }: { entries: ImportEntry[] }) {
  return <>
    <h2>CSV取り込み履歴</h2>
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

function Dashboard({ account, signOut }: { account: Account; signOut: () => void }) {
  const canWrite = account.role === 'admin' || account.role === 'accountant';
  const [months, setMonths] = useState<string[]>([]);
  const [salesDate, setSalesDate] = useState<string | null>(null);
  const [data, setData] = useState<Result | null>(null);
  const [tab, setTab] = useState<Tab>('ledger');
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [workspaceFilter, setWorkspaceFilter] = useState(false);
  const [navigation, setNavigation] = useState(0);
  const [collapsed, setCollapsed] = useState(false);
  const [showImport, setShowImport] = useState(false);
  const [showPaper, setShowPaper] = useState(false);

  function go(next: Tab, filtered = false, focus = false) {
    setTab(next);
    setWorkspaceFilter(filtered);
    setNavigation(value => value + 1);
    if (focus) requestAnimationFrame(() => document.querySelector<HTMLElement>('[data-work-heading]')?.focus());
  }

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

  function loadInitial() {
    return run(async () => {
      const catalog = await request<{ months: string[]; sales_date: string | null }>('/api/months');
      setMonths(catalog.months);
      setSalesDate(catalog.sales_date);
      setData(await request<Result>(`/api/months/${catalog.months[0]}`));
    });
  }

  useEffect(() => { void loadInitial(); }, []);

  function selectMonth(month: string) {
    void run(async () => {
      setData(await request<Result>(`/api/months/${month}`));
    });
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

  return <div className={`shell workbench ${collapsed ? "rail-collapsed" : ""}`}>
    <aside>
      <div className="rail-heading"><div className="brand"><span className="brandmark"><BrandMark /></span><div className="brand-text">
        <div className="logo">RentFlow<span>.</span></div><small>KAISOL</small>
      </div></div><button className="rail-toggle" aria-label={collapsed ? 'メニューを展開' : 'メニューを折りたたむ'}
        aria-expanded={!collapsed} aria-controls="workspace-nav" onClick={() => setCollapsed(!collapsed)}><Icon name="menu" /></button></div>
      <nav id="workspace-nav" aria-label="賃貸管理">
        {(Object.keys(tabs) as Tab[]).map(id => <button key={id} title={tabs[id][0]} aria-label={tabs[id][0]}
          aria-current={tab === id ? 'page' : undefined} className={tab === id ? 'active' : ''} onClick={() => go(id)}>
          <Icon name={id} /><span>{tabs[id][0]}</span>
        </button>)}
      </nav>
      <p className="notice">架空データ専用<br />実際の個人情報は入力しないでください。</p>
    </aside>
    <main>
      <header className="workspace-header">
        <div>{salesDate && <p className="sales-label">営業デモ · 架空データ</p>}<h1>家賃管理ダッシュボード</h1>
          {data && <p>{data.portfolio.units}戸・オーナー{data.portfolio.owners}名　|　基準日 {data.as_of}</p>}
        </div>
        <div className="actions header-controls"><label className="month-control">対象月
          <select disabled={busy || !data} value={data?.month ?? ''} onChange={event => selectMonth(event.target.value)}>
            {!data && <option value="">—</option>}
            {months.map(month => <option key={month} value={month}>{month.replace('-', '年')}月</option>)}
          </select>
        </label>
        <div><p>{account.organization} · {roles[account.role]}</p>
          <button onClick={signOut}>ログアウト</button>
        </div></div>
      </header>
      {busy && <p className="loading" role="status">処理中…</p>}
      {notice && <p role="status" className="success">{notice}</p>}
      {error && <p role="alert" className="error">{error}</p>}
      {error && !data && <button disabled={busy} onClick={() => void loadInitial()}>再読み込み</button>}
      {data && <>
        <Overview data={data} go={(target, filtered) => go(target, filtered, true)} />
        {canWrite && <div className="actions work-actions">
          <button className="primary" disabled={busy} onClick={() => setShowImport(true)}><Icon name="imports" />銀行明細を取り込む</button>
          <button disabled={busy} onClick={() => setShowPaper(!showPaper)} aria-expanded={showPaper}>紙の入金記録を入力</button>
        </div>}
        {showImport && <BankImport key={data.month} month={data.month} sample={Boolean(salesDate)}
          submit={importFile} close={() => setShowImport(false)} />}
        {showPaper && canWrite && <PaperEntry key={data.month} month={data.month} busy={busy}
          submit={(payment: PaperPayment) => mutate('/paper-entries', payment, '手入力の入金を登録しました。')} />}
        <section className="panel work-panel">
          {(tab === 'ledger' || tab === 'late') && <Ledger key={data.month + tab + navigation} data={data} tab={tab} unfinished={workspaceFilter} busy={busy || !canWrite} onContact={(id, contacted) => mutate('/contacts/' + id, { contacted }, '電話対応を記録しました。')} />}
          {tab === 'owner' && <Statements key={data.month + navigation} data={data} busy={busy} role={account.role} pendingOnly={workspaceFilter}
            onAction={(action, rows) => mutate('/statement-actions', {
              action, revisions: Object.fromEntries(rows.map(row => [row.property_id, row.revision])),
            }, `${rows.length} 件の明細を更新しました。`)} />}
          {tab === 'unknown' && <Review data={data} />}
          {tab === 'imports' && <ImportHistory entries={data.imports} />}
          {data.summary.unapplied_amount > 0 && <p className="foot">未充当の過入金 {yen(data.summary.unapplied_amount)}（送金集計の対象外）</p>}
          {tab === 'owner' && <p className="foot">試算明細です。実際の送金操作はありません。</p>}
        </section>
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
