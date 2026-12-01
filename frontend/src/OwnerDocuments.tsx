import { useEffect, useRef, useState } from 'react';
import { type Account, post, request } from './api';

export type Company = {
  name: string; address: string; phone: string; email: string; color: string;
  show_rooms: boolean; notes: string; logo: string | null;
};
export type Owner = {
  id: string; name: string; properties: { id: string; name: string }[]; total: number; complete: number;
  ready: boolean; recipient: string; prepared: boolean;
};
type Room = { room: string; expected: number; paid: number; balance: number };
type AdjustmentKind = 'repair' | 'cleaning' | 'income' | 'deduction';
const itemLabels: Record<AdjustmentKind, string> = {
  repair: '修繕費', cleaning: '清掃費', income: 'その他収入', deduction: 'その他控除',
};
type Adjustment = { kind: AdjustmentKind; name: string; amount: number; reason: string };
type Fee = { kind: 'rate' | 'fixed'; value: number };
type Rule = { scope: 'owner' | 'property'; target: string; fee: Fee | null; items: Adjustment[] };
type Property = {
  property_id: string; property_name: string; collected: number; fee: number; net: number;
  rooms: Room[]; financial: { fee: Fee; items: Adjustment[] };
};
type Document = {
  number: string; month: string; issued: string; name: string; company: Company;
  properties: Property[]; collected: number; fee: number; net: number;
};
const yen = (value: number) => '¥' + value.toLocaleString('ja-JP');
const date = (value: string) => new Date(value).toLocaleString('ja-JP', { timeZone: 'Asia/Tokyo' });

function Preview({ document, path }: { document: Document; path: string }) {
  const { company } = document;
  return <article className="owner-preview" aria-label="オーナー向けプレビュー" style={{ borderTop: "4px solid " + company.color }}>
    <div className="owner-letterhead">
      {company.logo && <img src={`data:image/png;base64,${company.logo}`} alt="管理会社ロゴ" />}
      <strong>{company.name}</strong>
    </div>
    <h3>賃料送金明細書</h3>
    <p>{document.month} · 発行日 {document.issued} · {document.number}</p>
    <h4>{document.name} 様</h4>
    <div className="owner-net"><span>差引送金予定額</span><strong>{yen(document.net)}</strong></div>
    <dl className="owner-totals">
      <div><dt>賃料回収額</dt><dd>{yen(document.collected)}</dd></div>
      <div><dt>管理手数料</dt><dd>{yen(document.fee)}</dd></div>
      {Object.entries(itemLabels).map(([kind, label]) => <div key={kind}><dt>{label}</dt>
        <dd>{yen(document.properties.flatMap(prop => prop.financial.items).filter(item => item.kind === kind)
          .reduce((sum, item) => sum + item.amount, 0))}</dd></div>)}
    </dl>
    {document.properties.map(row => <section key={row.property_id} className="owner-property">
      <h4>{row.property_name}</h4><p>賃料回収 {yen(row.collected)} · 管理手数料 {yen(row.fee)} · 送金予定 {yen(row.net)}</p>
      {!!row.financial.items.length && <ul>{row.financial.items.map((item, index) =>
        <li key={index}>{itemLabels[item.kind]} · {item.name} {yen(item.amount)} · {item.reason}</li>)}</ul>}
      {company.show_rooms && <details><summary>部屋別明細</summary><div className="tablewrap">
        <table><thead><tr><th>部屋</th><th>請求額</th><th>入金額</th><th>未収額</th></tr></thead>
          <tbody>{row.rooms.map(room => <tr key={room.room}><td>{room.room}</td><td>{yen(room.expected)}</td>
            <td>{yen(room.paid)}</td><td>{yen(room.balance)}</td></tr>)}</tbody></table>
      </div></details>}
    </section>)}
    <p className="owner-notes">備考 · {company.notes}</p>
    <p>{company.address} · {company.phone} · {company.email}</p>
    <p>Powered by KAISOL RentFlow</p>
    <div className="actions"><a className="button primary" href={path + '/download.pdf'}>個別PDF出力</a>
      <a className="button" href={path + '/download.xlsx'}>個別Excel出力</a></div>
  </article>;
}

export const needsPreparation = (owner: Owner) => owner.ready && !owner.prepared;

export function OwnerDocuments({ month, role, onDirty, waiting = false }: { waiting?: boolean; month: string; role: Account['role']; onDirty: (dirty: boolean) => void }) {
  const [onlyWaiting, setOnlyWaiting] = useState(waiting);
  const [owners, setOwners] = useState<Owner[]>([]);
  const [selected, setSelected] = useState<string[]>([]);
  const [active, setActive] = useState('');
  const [preview, setPreview] = useState<Document | null>(null);
  const [recipient, setRecipient] = useState('');
  const [query, setQuery] = useState('');
  const [busy, setBusy] = useState(true);
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');
  const root = `/api/months/${month}/owner-documents`;
  const visible = owners.filter(row => (!onlyWaiting || needsPreparation(row)) && (row.name + ' ' + row.properties.map(prop => prop.name).join(' '))
    .normalize('NFKC').toLowerCase().includes(query.normalize('NFKC').trim().toLowerCase()));
  const ready = owners.filter(row => row.ready);
  const target = owners.find(row => row.id === active);
  const details = useRef<HTMLElement>(null);
  const ownerPath = `${root}/${encodeURIComponent(active)}`;
  const queryString = new URLSearchParams(selected.filter(id => ready.some(row => row.id === id)).map(id => ['owner', id])).toString();
  const mayPrepare = role === 'admin' || role === 'accountant';
  const manage = role === 'admin';

  async function run(operation: () => Promise<void>) {
    setBusy(true); setError(''); setMessage('');
    try { await operation(); } catch (cause) { setError((cause as Error).message); }
    finally { setBusy(false); }
  }
  useEffect(() => {
    void run(async () => setOwners(await request<Owner[]>(root)));
  }, [root]);
  useEffect(() => {
    if (active) details.current?.scrollIntoView({ block: 'nearest' });
  }, [active]);
  useEffect(() => {
    onDirty(Boolean(target && manage && recipient !== target.recipient));
  }, [recipient, target, manage, onDirty]);

  return <section className="owner-documents" aria-label="オーナー向け個別明細書">
    <div className="toolbar ledger-toolbar"><h2>オーナー向け個別明細書</h2>
      <label className="check-label"><input type="checkbox" checked={onlyWaiting} onChange={event => { setOnlyWaiting(event.target.checked); setSelected([]); }} /> 送付準備待ちのみ</label><input type="search" aria-label="明細書のオーナー・物件検索" placeholder="オーナー名・物件名" value={query}
        onChange={event => setQuery(event.target.value)} /></div>
    {busy && <p className="loading" role="status">明細書を確認中…</p>}
    {error && <p role="alert" className="error">{error}</p>}
    {message && <p role="status" className="success">{message}</p>}
    <p>発行可能 {ready.length}名 / {owners.length}名。未確定の物件が残るオーナーは発行待ちです。</p>
    <section className="owner-delivery" aria-label="オーナー向け一括ZIP">
      <div className="toolbar"><h3>オーナー向け一括ZIP</h3>
        <label className="check-label"><input type="checkbox" checked={!!ready.length && ready.every(row => selected.includes(row.id))}
          disabled={!ready.length || busy} onChange={event => setSelected(event.target.checked ? ready.map(row => row.id) : [])} />
          発行可能なオーナーをすべて選択</label></div>
      <div className="actions">
        {ready.length > 0 && !busy && <>
          <a className="button" href={root + '/batch/pdf.zip'}>全発行可能 PDF ZIP</a>
          <a className="button" href={root + '/batch/xlsx.zip'}>全発行可能 Excel ZIP</a>
        </>}
        {queryString && !busy && <>
          <a className="button primary" href={root + '/batch/pdf.zip?' + queryString}>選択分 PDF ZIP</a>
          <a className="button" href={root + '/batch/xlsx.zip?' + queryString}>選択分 Excel ZIP</a>
        </>}
      </div>
    </section>
    <div className="tablewrap" role="region" aria-label="送付対象一覧" tabIndex={0}>
      <table><thead><tr><th>選択</th><th>オーナー・対象物件</th><th>確定状況</th><th>送付準備</th><th>操作</th></tr></thead>
        <tbody>{visible.map(row => <tr key={row.id}>
          <td>{row.ready ? <input type="checkbox" aria-label={`${row.name}（${row.id}）の明細書を選択`}
            checked={selected.includes(row.id)} onChange={event => setSelected(previous =>
              event.target.checked ? [...previous, row.id] : previous.filter(id => id !== row.id))} /> : '—'}</td>
          <td><strong>{row.name}</strong><small className="sub">{row.properties.map(prop => prop.name).join(' · ')}</small></td>
          <td>{row.complete}/{row.total}物件 <span className={row.ready ? 'status paid' : 'status overpaid'}>{row.ready ? '発行可能' : '発行待ち'}</span></td>
          <td>{row.prepared ? '準備済み' : row.recipient ? '未準備' : <span className="warning-text">送付先未設定</span>}</td>
          <td><button disabled={busy} aria-label={`${row.name}（${row.id}）の明細書を開く`}
            onClick={() => {
              if (target && recipient !== target.recipient && !window.confirm('未保存の送付先を破棄しますか？')) return;
              setActive(row.id); setRecipient(row.recipient); setPreview(null); setError('');
            }}>明細書・送付先</button></td>
        </tr>)}</tbody>
      </table>
    </div>
    {target && <section className="owner-delivery" aria-label="選択したオーナー" ref={details}>
      <h3>{target.name} · {target.id}</h3>
      {!target.ready && <p className="warning">未確定、または確認可能な確定スナップショットがない物件があります。</p>}
      {manage ? <form className="actions" onSubmit={event => {
        event.preventDefault(); void run(async () => {
          const updated = await post<Owner[]>(ownerPath + '/recipient', { address: recipient });
          setOwners(updated); setRecipient(updated.find(row => row.id === active)?.recipient ?? '');
          setMessage('送付先を保存しました。');
        });
      }}><label>送付先 <input type="email" value={recipient} maxLength={100} onChange={event => setRecipient(event.target.value)} /></label>
        <button disabled={busy}>送付先を保存</button></form> : <p>送付先　{target.recipient || '未設定'}</p>}
      <div className="actions">
        <button className="primary" disabled={busy || !target.ready} onClick={() => void run(async () => {
          setPreview(await request<Document>(ownerPath + '/preview'));
        })}>明細書をプレビュー</button>
        {mayPrepare && <button disabled={busy || !target.ready || !target.recipient || !preview}
          onClick={() => void run(async () => {
            setOwners(await post<Owner[]>(ownerPath + '/prepare'));
            setMessage('PDF・Excelの送付準備を記録しました。');
          })}>送付準備済みにする</button>}
      </div>
      {preview && <p>添付予定　{preview.number}.pdf / {preview.number}.xlsx</p>}
      <p className="foot">送付準備の記録として保存します。</p>
    </section>}
    {preview && <Preview document={preview} path={ownerPath} />}
  </section>;
}

type SettingEvent = { id: number; kind: string; target: string; actor: string; created_at: string };
type Settings = { company: Company; history: SettingEvent[] };
const settingLabels: Record<string, string> = { profile: '会社設定', finance: '収支・手数料', recipient: '送付先', prepare: '送付準備' };
const blankRule = (scope: Rule['scope'], target: string): Rule => ({ scope, target, fee: null, items: [] });

export function DocumentSettings({ month, targets, submitRule, onDirty }: {
  month: string; targets: { property_id: string; property_name: string; owner_id: string; owner: string }[];
  submitRule: (rule: Rule) => Promise<boolean>; onDirty: (dirty: boolean) => void;
}) {
  const [settings, setSettings] = useState<Settings | null>(null);
  const [company, setCompany] = useState<Company | null>(null);
  const [rules, setRules] = useState<Rule[]>([]);
  const [rule, setRule] = useState<Rule>(blankRule('property', targets[0]?.property_id ?? ''));
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [auditDetail, setAuditDetail] = useState<{ previous: unknown; current: unknown } | null>(null);
  const owners = Array.from(new Map(targets.map(row => [row.owner_id, row.owner])));
  const properties = targets.map(row => [row.property_id, row.property_name]);
  const options = rule.scope === 'property' ? properties : owners;
  const baseline = rules.find(item => item.scope === rule.scope && item.target === rule.target) ?? blankRule(rule.scope, rule.target);
  const ruleDirty = JSON.stringify(rule) !== JSON.stringify(baseline);
  useEffect(() => {
    onDirty(ruleDirty || Boolean(company && settings && JSON.stringify(company) !== JSON.stringify(settings.company)));
  }, [company, settings, ruleDirty, onDirty]);
  async function refresh() {
    const [current, configured] = await Promise.all([
      request<Settings>('/api/owner-document-settings'),
      request<Rule[]>(`/api/months/${month}/document-rules`),
    ]);
    setSettings(current); setCompany(previous => previous ?? current.company); setRules(configured);
    setRule(configured.find(item => item.scope === rule.scope && item.target === rule.target) ?? blankRule(rule.scope, rule.target));
  }
  useEffect(() => {
    void refresh().catch(cause => setError(cause.message)).finally(() => setBusy(false));
  }, [month]);
  function selectRule(scope: Rule['scope'], target: string) {
    if (ruleDirty && !window.confirm('未保存の収支設定を破棄しますか？')) return;
    setRule(rules.find(item => item.scope === scope && item.target === target) ?? blankRule(scope, target));
  }
  async function run(operation: () => Promise<void>) {
    setBusy(true); setError(''); setNotice('');
    try { await operation(); } catch (cause) { setError((cause as Error).message); }
    finally { setBusy(false); }
  }
  return <section className="document-settings">
    <h2 tabIndex={-1} data-work-heading>明細書・収支設定</h2>
    {error && <p role="alert" className="error">{error}</p>}
    {notice && <p role="status" className="success">{notice}</p>}
    {busy && <p role="status" className="loading">設定を確認中…</p>}
    {company && <form className="owner-settings-form" onSubmit={event => {
      event.preventDefault(); void run(async () => {
        const updated = await post<Settings>('/api/owner-document-settings', company);
        setSettings(updated); setCompany(updated.company); setNotice('会社設定を保存しました。');
      });
    }}>
      <h3>管理会社設定</h3>
      <div className="operation-fields">
        {([['name', '会社名', 160], ['address', '住所', 180], ['phone', '電話番号', 50], ['email', 'メールアドレス', 100]] as const)
          .map(([key, label, length]) => <label key={key}>{label}<input type={key === 'email' ? 'email' : key === 'phone' ? 'tel' : 'text'} value={company[key]} maxLength={length} required={key === 'name'}
            onChange={event => setCompany({ ...company, [key]: event.target.value })} /></label>)}
        <label>ブランドカラー<input type="color" value={company.color} onChange={event => setCompany({ ...company, color: event.target.value })} /></label>
        <label>会社ロゴ（PNG・JPEG）<input type="file" accept="image/png,image/jpeg" onChange={event => {
          const file = event.target.files?.[0];
          if (!file) return;
          if (file.size > 290000) { setError('ロゴは290KB以下を選択してください。'); return; }
          const reader = new FileReader();
          reader.onload = () => setCompany(previous => previous && ({ ...previous, logo: String(reader.result).split(',')[1] }));
          reader.readAsDataURL(file);
        }} /></label>
      </div>
      {company.logo && <div className="actions"><img className="settings-logo" src={`data:image/png;base64,${company.logo}`} alt="現在のロゴ" />
        <button type="button" onClick={() => { setCompany({ ...company, logo: null }); }}>ロゴを削除</button></div>}
      <label className="check-label"><input type="checkbox" checked={company.show_rooms}
        onChange={event => setCompany({ ...company, show_rooms: event.target.checked })} /> 部屋別明細を表示</label>
      <label>共通備考<textarea value={company.notes} maxLength={500}
        onChange={event => setCompany({ ...company, notes: event.target.value })} /></label>
      <button className="primary" disabled={busy}>会社設定を保存</button>
    </form>}
    <form className="owner-settings-form" onSubmit={event => {
      event.preventDefault(); void run(async () => {
        if (await submitRule(rule)) { await refresh(); setNotice('当月の収支・管理手数料を保存しました。'); }
      });
    }}>
      <h3>収支・管理手数料 · {month}</h3>
      <p>物件指定を優先し、定率は1円未満を切り捨てます。金額に影響する変更は再承認になります。</p>
      <div className="operation-fields">
        <label>設定範囲<select value={rule.scope} onChange={event => {
          const scope = event.target.value as Rule['scope'];
          selectRule(scope, (scope === 'owner' ? owners : properties)[0]?.[0] ?? '');
        }}><option value="property">物件</option><option value="owner">オーナー</option></select></label>
        <label>対象<select value={rule.target} onChange={event => selectRule(rule.scope, event.target.value)}>
          {options.map(([key, label]) => <option key={key} value={key}>{label} · {key}</option>)}
        </select></label>
        <label>手数料<select value={rule.fee?.kind ?? 'default'} onChange={event => setRule({
          ...rule, fee: event.target.value === 'default' ? null : { kind: event.target.value as Fee['kind'], value: 0 },
        })}><option value="default">既定の料率</option><option value="rate">定率（%）</option><option value="fixed">定額（円）</option></select></label>
        {rule.fee && <label>手数料の値<input type="number" min={0} required max={rule.fee.kind === 'rate' ? 100 : 100000000}
          step={rule.fee.kind === 'rate' ? '.01' : '1'} value={rule.fee.kind === 'rate' ? rule.fee.value / 100 : rule.fee.value}
          onChange={event => rule.fee && setRule({ ...rule, fee: { kind: rule.fee.kind,
            value: Math.round(Number(event.target.value) * (rule.fee.kind === 'rate' ? 100 : 1)) } })} /></label>}
      </div>
      {rule.scope === 'property' && <>
        {rule.items.map((item, index) => {
          const change = (value: Partial<Adjustment>) => setRule({ ...rule, items: rule.items.map((row, i) => i === index ? { ...row, ...value } : row) });
          return <div key={index} className="operation-fields adjustment">
            <label>区分<select value={item.kind} onChange={event => change({ kind: event.target.value as AdjustmentKind })}>
              {Object.entries(itemLabels).map(([kind, label]) => <option key={kind} value={kind}>{label}</option>)}</select></label>
            <label>項目名<input required maxLength={70} value={item.name} onChange={event => change({ name: event.target.value })} /></label>
            <label>金額（円）<input type="number" required min={1} max={100000000} step={1} value={item.amount}
              onChange={event => change({ amount: Number(event.target.value) })} /></label>
            <label>理由<input required maxLength={160} value={item.reason} onChange={event => change({ reason: event.target.value })} /></label>
            <button type="button" onClick={() => { setRule({ ...rule, items: rule.items.filter((_, i) => i !== index) }); }}>削除</button>
          </div>;
        })}
        <button type="button" disabled={rule.items.length >= 24} onClick={() => {
          setRule({ ...rule, items: [...rule.items, { kind: 'repair', name: '', amount: 1, reason: '' }] });
        }}>収支項目を追加</button>
      </>}
      <button className="primary" disabled={busy || !rule.target}>収支・手数料を保存</button>
    </form>
    <h3>設定の監査履歴</h3>
    {!settings?.history.length && <p>変更履歴はありません。</p>}
    <ul className="document-history">{settings?.history.map(event => <li key={event.id}>{date(event.created_at)} JST · {settingLabels[event.kind]} · {event.target} · {event.actor}
      <button onClick={() => void run(async () => setAuditDetail(await request(`/api/owner-document-settings/audit/${event.id}`)))}>変更内容</button>
    </li>)}</ul>
    {auditDetail && <details open><summary>変更前・変更後</summary><pre>{JSON.stringify(auditDetail, (key, value) =>
      key === 'logo' && value ? '画像あり' : value, 2)}</pre></details>}
  </section>;
}
