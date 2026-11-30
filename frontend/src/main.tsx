import { useEffect, useState } from 'react';
import { createRoot } from 'react-dom/client';
import './style.css';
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
  ledger: ['▤', '入金管理', '入金一覧'],
  late: ['◷', '滞納者一覧', '滞納者・電話対応'],
  owner: ['▱', 'オーナー送金', 'オーナー送金予定'],
  unknown: ['◇', '照合要確認', '照合要確認'],
  imports: ['↥', '取り込み履歴', 'CSV取り込み履歴'],
} as const;
type Tab = keyof typeof tabs;
type LedgerTab = 'ledger' | 'late';

const labels: Record<string, string> = { paid: '入金済', overdue: '滞納', pending: '期限前', overpaid: '過入金' };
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
const defaultCsvColumns = ['id', 'date', 'payer', 'amount'];
const csvFieldLabels = ['取引ID列', '入金日列', '振込名義列', '金額列'];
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

function Overview({ data, openApprovals }: { data: Result; openApprovals: () => void }) {
  const { expected, collected, overdue_count } = data.summary;
  const rate = expected ? collected / expected * 100 : 0;
  return <>
    <section className="metrics" aria-label="月次集計">
      {[
        ['請求総額', yen(expected)], ['照合済入金', yen(collected)],
        ['滞納残高', yen(data.delinquents.reduce((sum, row) => sum + row.balance, 0))],
        ['滞納件数', overdue_count + '件'],
      ].map(([label, value]) => <article key={label} className={label.startsWith('滞納') ? 'risk' : ''}>
        <div className="metriclabel"><small>{label}</small></div><h2>{value}</h2>
      </article>)}
    </section>
    <div className="overview-grid">
      <section className="collection collection-chart">
        <div className="chart-heading"><div><strong>月次入金進捗</strong><small>照合済入金の累計 / 請求総額</small></div>
          <b className="collectiontotal">{rate.toFixed(1)}%</b></div>
        <div className="chart-bars" role="img" aria-label={`基準日の入金率 ${rate.toFixed(1)}%、入金累計 ${yen(collected)}`}>
          {data.daily_collected.map((_, index) => {
            const total = data.daily_collected.slice(0, index + 1).reduce((sum, amount) => sum + amount, 0);
            return <span key={index} title={`${index + 1}日: ${yen(total)}`}
              style={{ height: `${expected ? total / expected * 100 : 0}%` }} />;
          })}
        </div>
        <div className="chart-axis"><span>1日</span>
          {data.daily_collected.length > 2 && <span>{Math.ceil(data.daily_collected.length / 2)}日</span>}
          {data.daily_collected.length > 1 && <span>{data.daily_collected.length}日</span>}
        </div>
      </section>
      <section className="approval-card">
        <h2>承認待ちの明細</h2>
        <strong>{data.approval_pending}<small> 件</small></strong>
        <button onClick={openApprovals}>送金明細を開く <span aria-hidden="true">→</span></button>
      </section>
    </div>
  </>;
}

function Ledger({ data, tab, busy, onContact }: {
  data: Result; tab: LedgerTab; busy: boolean; onContact: (id: string, contacted: boolean) => void;
}) {
  const [search, setSearch] = useState('');
  const [page, setPage] = useState(1);
  const late = tab === 'late';
  const source = late ? data.delinquents : data.ledger;
  const rows = source.filter(row => [row.name, row.property_name, row.room].some(value => value.includes(search.trim())));
  const size = 20;
  const pages = Math.ceil(rows.length / size);
  const current = Math.min(page, Math.max(1, pages));

  return <>
    <div className="toolbar">
      <h2>{tabs[tab][2]}</h2>
      <div className="actions">
        <input type="search" aria-label="氏名・物件・部屋で検索" placeholder="氏名・物件・部屋で検索" value={search}
          onChange={event => { setSearch(event.target.value); setPage(1); }} />
        {late && <button onClick={() => download(`delinquents-${data.month}.csv`, [
          ['物件', '部屋', '氏名', '電話', '滞納額', '対応'],
          ...source.map(row => [row.property_name, row.room, row.name, row.phone, row.balance, Boolean(data.contacts[row.id]?.[0]?.contacted) ? '対応済' : '未対応']),
        ])}>CSV出力</button>}
      </div>
    </div>
    {rows.length ? <div className="tablewrap" tabIndex={0} role="region" aria-label={tabs[tab][2]}>
      <table>
        <thead><tr><th>物件・部屋</th><th>契約者</th><th>請求額</th><th>入金額</th><th>残額</th><th>状態</th>{late && <th>電話対応</th>}</tr></thead>
        <tbody>{rows.slice((current - 1) * size, current * size).map(row => <tr key={row.id}>
          <td>{row.property_name}<small className="sub">{row.room}号室</small></td>
          <td>{row.name}{late && row.phone && <small className="sub">{row.phone}</small>}</td>
          <td>{yen(row.expected)}</td><td>{yen(row.paid)}</td><td>{yen(row.balance)}</td>
          <td><span className={'status ' + row.status}>{labels[row.status]}</span>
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
    </div> : <p className="empty">{search ? '検索条件に一致する契約はありません。' : 'この月の滞納はありません。'}</p>}
    <div className="pager">
      <span>{rows.length ? `${(current - 1) * size + 1}–${Math.min(current * size, rows.length)} / ` : ''}{rows.length}件</span>
      {pages > 1 && <div className="actions">
        <button disabled={current === 1} onClick={() => setPage(current - 1)}>前へ</button>
        <button disabled={current === pages} onClick={() => setPage(current + 1)}>次へ</button>
      </div>}
    </div>
  </>;
}

function Statements({ data, busy, role, onAction }: {
  data: Result; busy: boolean; role: Account['role']; onAction: (action: Action, rows: Statement[]) => void;
}) {
  const canApprove = role === 'admin' || role === 'approver';
  const canSubmit = role === 'admin' || role === 'accountant';
  const [selection, setSelection] = useState<Record<string, string>>({});
  const pending = data.statements.filter(row => row.status === 'pending');
  const selected = pending.filter(row => selection[row.property_id] === row.revision);
  const finalized = data.statements.some(row => row.status === 'finalized');
  return <>
    <div className="toolbar"><h2>オーナー送金予定</h2><div className="actions">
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
    <div className="tablewrap approval-table" tabIndex={0} role="region" aria-label="オーナー送金予定">
      <table role="table">
        <thead role="rowgroup"><tr role="row"><th scope="col">選択</th><th scope="col">物件 / オーナー</th><th scope="col">回収額</th>
          <th scope="col">手数料</th><th scope="col">送金予定額</th><th scope="col">状態・操作</th></tr></thead>
        <tbody role="rowgroup">{data.statements.map(row => {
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
    <h2>照合要確認</h2>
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
          <td>{entry.filename}<small className="sub">{entry.source === 'paper' ? '手入力' : 'CSV'} {entry.username ?? ''}</small></td><td>{entry.row_count}</td>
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
  const [csvColumns, setCsvColumns] = useState(defaultCsvColumns);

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

  function importFile(file: File, month: string) {
    void run(async () => {
      const body = new FormData();
      body.set('file', file);
      csvColumns.forEach(column => body.append('column_names', column));
      const path = `/api/months/${month}`;
      try {
        setData(await request<Result>(`${path}/imports`, { method: 'POST', body }));
        setNotice(`${file.name} を登録しました。`);
      } catch (cause) {
        const latest = await request<Result>(path).catch(() => null);
        if (latest) setData(latest);
        throw cause;
      }
    });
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

  return <div className={`shell ${salesDate ? "sales-shell" : ""}`}>
    <aside>
      <div className="brand"><span className="brandmark" aria-hidden="true">R</span><div>
        <div className="logo">RentFlow<span>.</span></div><small>KAISOL</small>
      </div></div>
      <nav aria-label="賃貸管理">
        {(Object.keys(tabs) as Tab[]).map(id => <button key={id} aria-current={tab === id ? 'page' : undefined}
          className={tab === id ? 'active' : ''} onClick={() => setTab(id)}>
          <span className="navicon" aria-hidden="true">{tabs[id][0]}</span>{tabs[id][1]}
        </button>)}
      </nav>
      <p className="notice">架空データ専用<br />実際の個人情報は入力しないでください。</p>
    </aside>
    <main>
      <header className="workspace-header">
        <div>{salesDate && <p className="sales-label">営業デモ · 架空データ</p>}<h1>家賃管理ダッシュボード</h1>
          {data && <p>{data.portfolio.units}戸・オーナー{data.portfolio.owners}名　|　基準日 {data.as_of}</p>}
          {data && salesDate && <button className="mobile-pending" onClick={() => setTab('owner')}>承認待ち {data.approval_pending}件</button>}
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
        <Overview data={data} openApprovals={() => setTab('owner')} />
      {data && canWrite && <section className="import">
        <span className="importicon" aria-hidden="true">↑</span>
        <div className="importcopy"><strong>銀行入金データを取り込む</strong><p>対象月のCSV（UTF-8 / CP932）</p>
          <details className="csv-mapping">
            <summary>CSVの列名を指定</summary>
            <div className="actions">
              {csvFieldLabels.map((label, index) => <label key={label} className="month-control">
                {label}<input value={csvColumns[index]} maxLength={100} disabled={busy}
                  onChange={event => setCsvColumns(csvColumns.map((name, i) => i === index ? event.target.value : name))} />
              </label>)}
            </div>
          </details>
        </div>
        <div className="actions">
        {salesDate && <a className="button" href={`/api/months/${data.month}/sample.csv`}>対象月のサンプルCSV</a>}
        <label className="primary" aria-disabled={busy}>CSVを選択
          <input type="file" accept=".csv" disabled={busy} onChange={event => {
            const file = event.target.files?.[0];
            if (file) importFile(file, data.month);
            event.target.value = '';
          }} />
        </label></div>
      </section>}
      {data && canWrite && <PaperEntry key={data.month} month={data.month} busy={busy}
        submit={(payment: PaperPayment) => mutate('/paper-entries', payment, '手入力の入金を登録しました。')} />}
        <section className="panel">
          {(tab === 'ledger' || tab === 'late') && <Ledger key={data.month + tab} data={data} tab={tab} busy={busy || !canWrite} onContact={(id, contacted) => mutate('/contacts/' + id, { contacted }, '電話対応を記録しました。')} />}
          {tab === 'owner' && <Statements key={data.month} data={data} busy={busy} role={account.role}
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
