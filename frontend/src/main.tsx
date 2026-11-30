import { useEffect, useState } from 'react';
import { createRoot } from 'react-dom/client';
import './style.css';

type Row = {
  id: string; property_name: string; room: string; name: string; phone: string;
  expected: number; paid: number; balance: number; unapplied: number; status: string;
};
type Statement = {
  property_id: string; property_name: string; owner: string; collected: number; fee: number; net: number;
};
type ImportEntry = {
  id: number; filename: string; created_at: string; row_count: number; status: string; detail: string;
};
type Result = {
  month: string; as_of: string; ledger: Row[]; delinquents: Row[];
  unresolved: { id: string; payer: string; amount: number; reason: string }[];
  statements: Statement[]; imports: ImportEntry[];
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
const yen = (amount: number) => '¥' + amount.toLocaleString('ja-JP');

async function request<T>(url: string, options?: RequestInit): Promise<T> {
  const response = await fetch(url, options);
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new Error(typeof body?.detail === 'string' ? body.detail : 'データを取得できませんでした。');
  }
  return response.json();
}

function download(name: string, rows: (string | number)[][]) {
  const csv = rows.map(row => row.map(value => {
    let text = String(value);
    if (typeof value === 'string' && /^[=+@\-\t\r]/.test(text)) text = "'" + text;
    return '"' + text.replace(/"/g, '""') + '"';
  }).join(',')).join('\r\n');
  const url = URL.createObjectURL(new Blob(['\ufeff', csv], { type: 'text/csv;charset=utf-8' }));
  const link = document.createElement('a');
  link.href = url;
  link.download = name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function Overview({ data }: { data: Result }) {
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
    <section className="collection">
      <div><strong>入金進捗</strong><small>照合済入金 / 請求総額</small></div>
      <progress aria-label="入金進捗" max={100} value={rate} />
      <b className="collectiontotal">{rate.toFixed(1)}%</b>
    </section>
  </>;
}

function Ledger({ data, tab, called, setCalled }: {
  data: Result; tab: LedgerTab; called: string[]; setCalled: (ids: string[]) => void;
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
          ...source.map(row => [row.property_name, row.room, row.name, row.phone, row.balance, called.includes(row.id) ? '対応済' : '未対応']),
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
          {late && <td><label><input type="checkbox" checked={called.includes(row.id)}
            onChange={event => setCalled(event.target.checked ? [...called, row.id] : called.filter(id => id !== row.id))} /> 対応済</label></td>}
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

function Statements({ data }: { data: Result }) {
  return <>
    <div className="toolbar"><h2>オーナー送金予定</h2><div className="actions">
      <button onClick={() => download(`owner-statements-${data.month}.csv`, [
        ['物件', 'オーナー', '回収額', '手数料', '送金予定額'],
        ...data.statements.map(row => [row.property_name, row.owner, row.collected, row.fee, row.net]),
      ])}>CSV出力</button>
      <a className="button" href={`/api/months/${data.month}/statements.pdf`}>PDF出力</a>
      <a className="button primary" href={`/api/months/${data.month}/statements.xlsx`}>Excel出力</a>
    </div></div>
    <p>送金予定総額 <strong>{yen(data.statements.reduce((sum, row) => sum + row.net, 0))}</strong></p>
    <div className="tablewrap" tabIndex={0} role="region" aria-label="オーナー送金予定">
      <table>
        <thead><tr><th>物件</th><th>オーナー</th><th>回収額</th><th>手数料</th><th>送金予定額</th></tr></thead>
        <tbody>{data.statements.map(row => <tr key={row.property_id}>
          <td>{row.property_name}</td><td>{row.owner}</td><td>{yen(row.collected)}</td>
          <td>{yen(row.fee)}</td><td><strong>{yen(row.net)}</strong></td>
        </tr>)}</tbody>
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
        <thead><tr><th>日時（JST）</th><th>ファイル</th><th>取引件数</th><th>結果</th><th>詳細</th></tr></thead>
        <tbody>{entries.map(entry => <tr key={entry.id}>
          <td>{new Date(entry.created_at).toLocaleString('ja-JP', { timeZone: 'Asia/Tokyo' })}</td>
          <td>{entry.filename}</td><td>{entry.row_count}</td>
          <td><span className={`status ${entry.status === 'accepted' ? 'paid' : 'overpaid'}`}>{importLabels[entry.status]}</span></td>
          <td>{entry.detail || '—'}</td>
        </tr>)}</tbody>
      </table>
    </div> : <p className="empty">この月の取り込み履歴はありません。</p>}
  </>;
}

function App() {
  const [months, setMonths] = useState<string[]>([]);
  const [data, setData] = useState<Result | null>(null);
  const [tab, setTab] = useState<Tab>('ledger');
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [called, setCalled] = useState<string[]>([]);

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
      const catalog = await request<{ months: string[] }>('/api/months');
      setMonths(catalog.months);
      setData(await request<Result>(`/api/months/${catalog.months[0]}`));
    });
  }

  useEffect(() => { void loadInitial(); }, []);

  function selectMonth(month: string) {
    void run(async () => {
      setData(await request<Result>(`/api/months/${month}`));
      setCalled([]);
    });
  }

  function importFile(file: File, month: string) {
    void run(async () => {
      const body = new FormData();
      body.set('file', file);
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

  return <div className="shell">
    <aside>
      <div className="brand"><span className="brandmark" aria-hidden="true">R</span><div>
        <div className="logo">RentFlow<span>.</span></div><small>BY KAISOL</small>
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
      <header>
        <div><h1>家賃管理ダッシュボード</h1>
          {data && <p>{data.portfolio.units}戸・オーナー{data.portfolio.owners}名　|　基準日 {data.as_of}</p>}
        </div>
        <label className="month-control">対象月
          <select disabled={busy || !data} value={data?.month ?? ''} onChange={event => selectMonth(event.target.value)}>
            {!data && <option value="">—</option>}
            {months.map(month => <option key={month} value={month}>{month.replace('-', '年')}月</option>)}
          </select>
        </label>
      </header>
      {data && <section className="import">
        <span className="importicon" aria-hidden="true">↑</span>
        <div className="importcopy"><strong>銀行入金データを取り込む</strong><p>対象月のCSV（UTF-8 / CP932）・指定列 id,date,payer,amount</p></div>
        <label className="primary" aria-disabled={busy}>CSVを選択
          <input type="file" accept=".csv" disabled={busy} onChange={event => {
            const file = event.target.files?.[0];
            if (file) importFile(file, data.month);
            event.target.value = '';
          }} />
        </label>
      </section>}
      {busy && <p role="status">処理中…</p>}
      {notice && <p role="status" className="success">{notice}</p>}
      {error && <p role="alert" className="error">{error}</p>}
      {error && !data && <button disabled={busy} onClick={() => void loadInitial()}>再読み込み</button>}
      {data && <>
        <Overview data={data} />
        <section className="panel">
          {(tab === 'ledger' || tab === 'late') && <Ledger key={data.month + tab} data={data} tab={tab} called={called} setCalled={setCalled} />}
          {tab === 'owner' && <Statements data={data} />}
          {tab === 'unknown' && <Review data={data} />}
          {tab === 'imports' && <ImportHistory entries={data.imports} />}
          {data.summary.unapplied_amount > 0 && <p className="foot">未充当の過入金 {yen(data.summary.unapplied_amount)}（送金集計の対象外）</p>}
          {tab === 'late' && <p className="foot">電話対応のチェックはこの画面でのみ管理します。</p>}
          {tab === 'owner' && <p className="foot">試算明細です。実際の送金操作はありません。</p>}
        </section>
      </>}
    </main>
  </div>;
}

createRoot(document.getElementById('root')!).render(<App />);
