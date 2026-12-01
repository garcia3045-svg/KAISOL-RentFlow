import { useEffect, useState } from 'react';
import { type Account, post, request } from './api';

type Kind = 'contract' | 'disclosure' | 'special' | 'amendment';
type Case = {
  id?: number; revision: number; title: string; seller: string; buyer: string; property: string;
  price: number | null; deposit: number | null; contract_date: string | null; settlement_date: string | null;
  delivery_date: string | null; special: string; location?: string; area?: string; assignee: string; examiner: string; progress: string;
};
type Version = { id: number; kind: Kind; number: number; status: string; reason: string; actor: string; created_at: string };
type Issue = {
  id: string; target: string; reason: string; severity: 'notice' | 'major' | 'expert'; candidate?: string;
  status: string; resolution?: string; basis?: { reference: string; source: string; condition: string; verified: string };
};
type Document = Version & { content: string; issues: Issue[] };
type Detail = Case & {
  versions: Version[]; originals: { id: number; filename: string; extraction: string; version_id: number | null }[];
  history: { id: number; created_at: string; actor: string; action: string; detail: string }[];
};
type Catalog = { cases: Case[]; kinds: Record<Kind, string>; disclaimer: string; limitations: string;
  members: { name: string; role: Account['role'] }[] };
type Diff = { changes: { kind: string; index: number; before: string; after: string }[]; limitations: string };
type Rule = { id?: number; kind: Kind | 'all'; target: string; text: string; reason: string; candidate: string;
  severity: Issue['severity']; references_law: boolean; basis: Issue['basis'] | null };
type Settings = { templates: Record<Kind, string>; rules: Rule[]; history: Detail['history'] };

const status: Record<string, string> = { draft: '下書き', pending: '確認申請済み', changes: '修正依頼', approved: '承認済み', finalized: '確定済み' };
const severity = { notice: '参考', major: '重大', expert: '専門家確認' };
const findingStatus: Record<string, string> = { open: '未確認', resolved: '確認済み', adopted: '採用', rejected: '候補却下' };
const JST = (value: string) => new Date(value.replace(' ', 'T') + 'Z').toLocaleString('ja-JP', { timeZone: 'Asia/Tokyo' });
const root = '/api/legal';
const fields = [
  ['title', '案件名'], ['seller', '売主'], ['buyer', '買主'], ['property', '物件'],
  ['location', '物件所在地'], ['area', '専有面積'], ['price', '売買価格（円）'], ['deposit', '手付金（円）'], ['contract_date', '契約日'],
  ['settlement_date', '決済日'], ['delivery_date', '引渡日'], ['special', '特約事項'],
] as const;
const blankCase = (): Case => ({
  revision: 0, title: '', seller: '', buyer: '', property: '', price: null, deposit: null, contract_date: null,
  settlement_date: null, delivery_date: null, special: '', assignee: '', examiner: '', progress: '準備中',
});
const blankRule = (): Rule => ({ kind: 'all', target: '', text: '', reason: '', candidate: '', severity: 'notice', references_law: false, basis: null });

export function Legal({ account, onDirty, caseId, queue, create, settingsOnly, reviewing, factsOnly, onDocument, onReview, onCase, onCloseNew }: {
  account: Account; onDirty: (value: boolean) => void; caseId?: number; queue?: string;
  create?: boolean; settingsOnly?: boolean; reviewing?: boolean; factsOnly?: boolean;
  onDocument: () => void; onReview: () => void; onCloseNew: () => void; onCase: (id: number, saved?: boolean) => void;
}) {
  const [catalog, setCatalog] = useState<Catalog | null>(null);
  const [detail, setDetail] = useState<Detail | null>(null);
  const [caseForm, setCaseForm] = useState<Case | null>(() => create && ['admin', 'accountant'].includes(account.role) ? blankCase() : null);
  const [kind, setKind] = useState<Kind>('contract');
  const [document, setDocument] = useState<Document | null>(null);
  const [text, setText] = useState('');
  const [reason, setReason] = useState('');
  const [auto, setAuto] = useState(true);
  const [pane, setPane] = useState<'editor' | 'review' | 'diff' | 'history'>(reviewing ? 'review' : 'editor');
  const [before, setBefore] = useState('');
  const [after, setAfter] = useState('');
  const [granularity, setGranularity] = useState('paragraph');
  const [diff, setDiff] = useState<Diff | null>(null);
  const [settings, setSettings] = useState<Settings | null>(null);
  const [template, setTemplate] = useState('');
  const [templateKind, setTemplateKind] = useState<Kind>('contract');
  const [rule, setRule] = useState<Rule>(blankRule());
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState('');
  const [error, setError] = useState('');
  const writer = ['admin', 'accountant'].includes(account.role);
  const reviewer = account.role === 'approver';
  const versions = detail?.versions.filter(row => row.kind === kind) ?? [];
  const latest = versions[0]?.id ?? null;
  const path = detail ? `${root}/cases/${detail.id}` : '';
  const changed = Boolean(document && text !== document.content);
  const templateDirty = Boolean(settings && template !== settings.templates[templateKind]);
  const ruleDirty = JSON.stringify(rule) !== JSON.stringify(settings?.rules.find(entry => entry.id === rule.id) ?? blankRule());
  const confirmation = () => !(changed || caseForm) || window.confirm('未保存の本文・案件情報を破棄しますか？');

  async function run(operation: () => Promise<void>) {
    setBusy(true); setError(''); setNotice('');
    try { await operation(); } catch (cause) { setError((cause as Error).message); }
    finally { setBusy(false); }
  }
  useEffect(() => {
    void run(async () => {
      setCatalog(await request<Catalog>(root + '/cases'));
      if (caseId) await openCase(String(caseId));
      if (settingsOnly) {
        const response = await request<Settings>(root + '/settings');
        setSettings(response); setTemplate(response.templates[templateKind]);
      }
    });
  }, []);
  useEffect(() => { onDirty(changed || Boolean(caseForm) || templateDirty || ruleDirty); }, [changed, caseForm, templateDirty, ruleDirty, onDirty]);

  function display(value: Document | null) {
    setDocument(value); setText(value?.content ?? ''); setReason('');
  }

  async function openCase(id: string) {
    const base = `${root}/cases/${id}`;
    const value = await request<Detail>(base);
    const latest = value.versions.filter((row, index, all) => all.findIndex(candidate => candidate.kind === row.kind) === index);
    const queuedStatus = queue === 'review' ? 'pending' : queue === 'finalize' ? 'approved' : queue;
    const nextKind = queue === 'create'
      ? (['contract', 'disclosure'] as const).find(candidate => !latest.some(row => row.kind === candidate))
      : latest.find(row => row.status === queuedStatus)?.kind;
    const selected = nextKind ?? 'contract';
    const first = latest.find(row => row.kind === selected);
    setDetail(value); setCaseForm(null); setKind(selected); setDiff(null); setPane(reviewing ? 'review' : 'editor');
    display(first ? await request<Document>(base + '/versions/' + first.id) : null);
  }

  async function saveVersion(source: 'edit' | 'generate' | 'restore', why: string, origin?: number) {
    const value = await post<Document>(path + '/versions', { kind, source, content: text, expected: latest, origin, reason: why });
    setDetail(await request<Detail>(path)); display(value);
    setNotice(source === 'edit' && why === '下書きの自動保存' ? '下書きを自動保存しました。' : '新しい下書きを保存しました。');
  }
  useEffect(() => {
    if (!auto || !writer || !changed || busy || error || document?.id !== latest) return;
    const timer = window.setTimeout(() => void run(() => saveVersion('edit', reason.trim() || '下書きの自動保存')), 2200);
    return () => window.clearTimeout(timer);
  }, [auto, changed, text, reason, busy, error, document?.id, latest]);

  const query = new URLSearchParams({ before, after, unit: granularity }).toString();
  return <section className="legal-workspace">
    {detail && <h2 tabIndex={-1} data-work-heading>{detail.title}</h2>}
    <p className="warning">{catalog?.disclaimer ?? '架空案件の検証用 · 専門家確認を行ってください。'}</p>
    {error && <p role="alert" className="error">{error}</p>}
    {notice && <p role="status" className="success">{notice}</p>}
    {busy && <p role="status" className="loading">案件を処理中…</p>}
    {!create && !settingsOnly && <div className="actions legal-top">
      <label>契約案件<select value={detail?.id ?? ''} disabled={busy || !catalog} onChange={event => {
        if (event.target.value) onCase(Number(event.target.value));
      }}><option value="">案件を選択</option>{catalog?.cases.map(item =>
        <option key={item.id} value={item.id}>{item.title} · {item.progress}</option>)}</select></label>
      {writer && <button disabled={busy} onClick={() => { if (confirmation()) setCaseForm(blankCase()); }}>新規案件</button>}
      {writer && detail && <button disabled={busy} onClick={() => setCaseForm(detail)}>案件情報を編集</button>}
    </div>}
    {caseForm && <form className="owner-settings-form" onSubmit={event => {
      event.preventDefault(); void run(async () => {
        const value = await post<Detail>(root + '/cases' + (caseForm.id ? '?cid=' + caseForm.id : ''), caseForm);
        if (!caseForm.id && value.id) { onCase(value.id, true); return; }
        setCatalog(await request<Catalog>(root + '/cases')); await openCase(String(value.id));
        setNotice('案件情報を保存しました。');
      });
    }}><h3>案件情報</h3>
      <div className="operation-fields">{fields.map(([key, label]) => {
        const numeric = key === 'price' || key === 'deposit';
        const date = key.endsWith('_date');
        return <label key={key}>{label}<input type={numeric ? 'number' : date ? 'date' : 'text'}
          min={numeric ? 0 : undefined} required={key === 'title'} value={caseForm[key] ?? ''}
          onChange={event => setCaseForm({ ...caseForm, [key]: numeric ? (event.target.value === '' ? null : Number(event.target.value))
            : date ? event.target.value || null : event.target.value })} /></label>;
      })}
        {(['assignee', 'examiner'] as const).map(key => <label key={key}>{key === 'assignee' ? '担当者' : '宅建士（確認担当）'}
          <select value={caseForm[key]} onChange={event => setCaseForm({ ...caseForm, [key]: event.target.value })}>
            <option value="">未割当</option>{catalog?.members.filter(member => key === 'examiner' ? member.role === 'approver'
              : ['admin', 'accountant'].includes(member.role)).map(member => <option key={member.name}>{member.name}</option>)}
          </select></label>)}
        <label>案件進捗<select value={caseForm.progress} onChange={event => setCaseForm({ ...caseForm, progress: event.target.value })}>
          {['準備中', '審査中', '決済待ち', '完了'].map(value => <option key={value}>{value}</option>)}</select></label>
      </div>
      <div className="actions"><button type="button" onClick={() => {
        if (!window.confirm('案件情報の編集を閉じますか？')) return;
        if (create) onCloseNew();
        else setCaseForm(null);
      }}>閉じる</button><button className="primary" disabled={busy}>案件情報を保存</button></div>
    </form>}
    {settings && <details open className="collect-editor">
      <summary>社内テンプレート・審査ルール</summary>
      <p>管理者が確認済みの文章・審査条件を登録します。書類は引き続き検証用です。</p>
      <form className="owner-settings-form" onSubmit={event => {
        event.preventDefault(); void run(async () => {
          setSettings(await post<Settings>(root + '/templates/' + templateKind, { body: template })); setNotice('テンプレートを保存しました。');
        });
      }}>
        <label>対象テンプレート<select value={templateKind} onChange={event => {
          const next = event.target.value as Kind;
          if (templateDirty && !window.confirm('未保存のテンプレートを破棄しますか？')) return;
          setTemplateKind(next); setTemplate(settings.templates[next]);
        }}>{Object.entries(catalog?.kinds ?? {}).map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></label>
        <label>テンプレート本文<textarea rows={6} required maxLength={10000} value={template} onChange={event => setTemplate(event.target.value)} /></label>
        <button disabled={busy} className="primary">テンプレートを保存</button>
      </form>
      <form className="owner-settings-form" onSubmit={event => {
        event.preventDefault(); void run(async () => {
          setSettings(await post<Settings>(root + '/rules' + (rule.id ? '?rule_id=' + rule.id : ''), rule));
          setRule(blankRule()); setNotice('審査ルールを保存しました。');
        });
      }}>
        <h3>社内審査ルール</h3>
        <label>編集する審査ルール<select value={rule.id ?? ''} onChange={event => setRule(
          settings.rules.find(item => item.id === Number(event.target.value)) ?? blankRule())}>
          <option value="">新規登録</option>{settings.rules.map(item => <option key={item.id} value={item.id}>{item.target}</option>)}
        </select></label>
        <div className="operation-fields">
          <label>対象書類<select value={rule.kind} onChange={event => setRule({ ...rule, kind: event.target.value as Rule['kind'] })}>
            <option value="all">すべて</option>{Object.entries(catalog?.kinds ?? {}).map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></label>
          {(['target', 'text', 'reason', 'candidate'] as const).map((key, index) => <label key={key}>{['対象箇所', '必要文字列', '確認理由', '修正候補'][index]}
            <input required={key !== 'candidate'} value={rule[key]} onChange={event => setRule({ ...rule, [key]: event.target.value })} /></label>)}
          <label>重要度<select value={rule.severity} onChange={event => setRule({ ...rule, severity: event.target.value as Issue['severity'] })}>
            {Object.entries(severity).map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></label>
        </div>
        <label className="check-label"><input type="checkbox" checked={rule.references_law} onChange={event => setRule({
          ...rule, references_law: event.target.checked, severity: event.target.checked ? 'expert' : rule.severity,
          basis: event.target.checked ? { reference: '', source: '', condition: '', verified: '' } : null,
        })} /> 確認済みの法令を参照</label>
        {rule.basis && <div className="operation-fields">{(['reference', 'source', 'condition', 'verified'] as const).map((key, index) =>
          <label key={key}>{['根拠', '出典', '適用条件', '確認日'][index]}<input required type={key === 'verified' ? 'date' : 'text'}
            value={rule.basis![key]} onChange={event => setRule({ ...rule, basis: { ...rule.basis!, [key]: event.target.value } })} /></label>)}</div>}
        <button className="primary" disabled={busy}>審査ルールを保存</button>
      </form>
      <details><summary>設定監査履歴</summary><ul>{settings.history.map(event =>
        <li key={event.id}>{JST(event.created_at)} JST · {event.actor} · {event.action}</li>)}</ul></details>
    </details>}
    {detail && !caseForm && <>
      <details open={factsOnly || undefined} className="collect-editor case-facts"><summary>案件概要 · {detail.progress}</summary>
        <p>{detail.seller} → {detail.buyer} · {detail.property}</p>
        <small>担当 {detail.assignee || '未割当'} · 宅建士 {detail.examiner || '未割当'}</small>
        <p>契約 {detail.contract_date || '未定'} · 決済 {detail.settlement_date || '未定'} · 引渡 {detail.delivery_date || '未定'}</p></details>
      {factsOnly ? <div className="actions"><button className="primary" onClick={onDocument}>契約書類を開く</button>
        <button onClick={onReview}>審査を開く</button></div> : <>
      <div className="actions legal-top legal-document-tools">
        <label>書類種別<select aria-label="書類種別" disabled={busy} value={kind} onChange={event => {
          const next = event.target.value as Kind;
          if (!confirmation()) return;
          setKind(next); setDiff(null); setBefore(''); setAfter('');
          const first = detail.versions.find(row => row.kind === next);
          void run(async () => display(first ? await request<Document>(path + '/versions/' + first.id) : null));
        }}>{Object.entries(catalog?.kinds ?? {}).map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></label>
        {writer && pane === 'editor' && <button disabled={busy} onClick={() => { if (confirmation()) void run(() => saveVersion('generate', '案件情報から生成')); }}>テンプレートから生成</button>}
        {writer && (pane === 'editor' || pane === 'history') && <label className="button file-action legal-file">原本を取り込む<input type="file" accept=".docx,.pdf" disabled={busy}
          onChange={event => {
            const file = event.target.files?.[0]; event.target.value = '';
            if (!file || !confirmation()) return;
            void run(async () => {
              const body = new FormData(); body.set('file', file);
              const data = await request<Detail>(`${path}/originals?kind=${kind}`, { method: 'POST', body });
              setDetail(data); const item = data.originals[0]; setPane('history');
              if (item.version_id) display(await request<Document>(path + '/versions/' + item.version_id));
              setNotice(item.extraction);
            });
          }} /></label>}
      </div>
      <nav className="context-nav legal-mode" aria-label="書類ワークスペース">
        {([['editor', '本文'], ['review', 'ルール検査'], ['diff', '差分比較'], ['history', '原本・履歴']] as const).map(([key, label]) =>
          <button key={key} aria-current={pane === key ? 'page' : undefined} onClick={() => setPane(key)}>{label}</button>)}
      </nav>
      <div className={'legal-grid legal-pane-' + pane}>
        <section className="collect-editor legal-editor">
          <div className="actions legal-top"><h3>書類本文</h3>
            <label>版<select aria-label="表示する版" value={document?.id ?? ''} disabled={busy} onChange={event => {
              if (confirmation()) void run(async () => display(await request<Document>(path + '/versions/' + event.target.value)));
            }}>
              {!document && <option value="">版を選択</option>}
              {versions.map(row => <option key={row.id} value={row.id}>版 {row.number} · {status[row.status]}</option>)}
            </select></label></div>
          {document ? <>
            <label className="legal-text">書類本文<textarea aria-label="書類本文" rows={18} value={text} maxLength={50000}
              readOnly={!writer || busy || document.id !== latest}
              onChange={event => { setText(event.target.value); if (error) setError(''); }} /></label>
            {(writer || reviewer) && <label className="legal-reason">変更・確認理由<input maxLength={300} value={reason}
              onChange={event => setReason(event.target.value)} /></label>}
            <div className="actions">
              {writer && <label className="check-label"><input type="checkbox" checked={auto} onChange={event => setAuto(event.target.checked)} /> 自動保存</label>}
              {writer && document.id === latest && <button className="primary" disabled={busy || !changed || !reason.trim()}
                onClick={() => void run(() => saveVersion('edit', reason))}>新しい下書きに保存</button>}
              {writer && document.id !== latest && <button disabled={busy || !reason.trim()} onClick={() => void run(() =>
                saveVersion('restore', reason, document.id))}>この版を新しい下書きに復元</button>}
              <a className="button" href={`${path}/versions/${document.id}/download.pdf`}>書類PDF</a>
              <a className="button" href={`${path}/versions/${document.id}/download.docx`}>履歴付きWord</a>
            </div>
            {document.id === latest && !changed && <div className="actions legal-top">
              {([[writer && detail.assignee === account.username && document.status === 'draft', 'submit', '確認申請'],
                [reviewer && detail.examiner === account.username && document.status === 'pending', 'changes', '修正依頼'],
                [reviewer && detail.examiner === account.username && document.status === 'pending', 'approve', '承認'],
                [writer && detail.assignee === account.username && document.status === 'approved', 'finalize', '確定']] as const)
                .filter(([allowed]) => allowed).map(([, action, label]) => <button key={action} disabled={busy || !reason.trim()}
                  onClick={() => void run(async () => {
                    display(await post<Document>(`${path}/versions/${document.id}/decision`, { action, reason }));
                    setDetail(await request<Detail>(path)); setNotice(label + 'を記録しました。');
                  })}>{label}</button>)}
            </div>}
          </> : <p className="empty">原本を取り込むか、テンプレートから下書きを作成してください。</p>}
        </section>
        {pane !== 'editor' && <section className="collect-editor legal-inspector">
          {pane === 'review' && <>
            <h3>ルール検査結果</h3>
            {document && <button disabled={busy || changed} onClick={() => void run(async () =>
              display(await request<Document>(`${path}/versions/${document.id}`)))}>最新の検査結果を確認</button>}
            {document && !document.issues.length && <p>設定された検査ルールの指摘はありません。担当者による確認が必要です。</p>}
            {document?.issues.map(issue => <article className="legal-issue" key={issue.id}>
              <strong>{severity[issue.severity]} · {issue.target}</strong><p>{issue.reason}</p>
              <small>{findingStatus[issue.status]}{issue.resolution && ` · ${issue.resolution}`}</small>
              {issue.candidate && <p>修正候補：{issue.candidate}</p>}
              {issue.basis && <p>根拠：{issue.basis.reference} · 出典 {issue.basis.source} · 条件 {issue.basis.condition} · 確認日 {issue.basis.verified}</p>}
              <div className="actions">
                <button onClick={() => {
                  const editor = window.document.querySelector<HTMLTextAreaElement>('[aria-label="書類本文"]');
                  const start = editor?.value.indexOf(issue.target) ?? -1;
                  if (editor) {
                    setPane('editor');
                    requestAnimationFrame(() => {
                      editor.focus(); editor.setSelectionRange(Math.max(0, start), start < 0 ? 0 : start + issue.target.length);
                    });
                  }
                }}>{document.content.includes(issue.target) ? '本文の箇所へ' : '本文を開く'}</button>
                {document.id === latest && !['approved', 'finalized'].includes(document.status) &&
                  ([[writer && Boolean(issue.candidate), 'adopt', '候補を採用'], [writer, 'reject', '候補を却下'],
                    [reviewer && detail.examiner === account.username, 'resolve', '確認済みと記録']] as const).filter(([allowed]) => allowed)
                    .map(([, action, label]) => <button key={action} disabled={busy || changed || !reason.trim()}
                      onClick={() => void run(async () => {
                        display(await post<Document>(`${path}/versions/${document.id}/findings/${issue.id}`, { action, reason }));
                        setDetail(await request<Detail>(path)); setNotice('指摘の対応を記録しました。');
                      })}>{label}</button>)}
              </div>
            </article>)}
          </>}
          {pane === 'diff' && <>
            <h3>版の比較</h3>
            <p>{catalog?.limitations}</p>
            <div className="actions legal-top">
              <label>修正前<select value={before} onChange={event => { setBefore(event.target.value); setDiff(null); }}>
                <option value="">選択</option>{versions.map(row => <option key={row.id} value={row.id}>版 {row.number}</option>)}</select></label>
              <label>修正後<select value={after} onChange={event => { setAfter(event.target.value); setDiff(null); }}>
                <option value="">選択</option>{versions.map(row => <option key={row.id} value={row.id}>版 {row.number}</option>)}</select></label>
              <label>比較単位<select value={granularity} onChange={event => { setGranularity(event.target.value); setDiff(null); }}>
                <option value="clause">条項</option><option value="paragraph">段落</option><option value="character">文字</option></select></label>
              <button disabled={busy || !before || !after || before === after} onClick={() => void run(async () =>
                setDiff(await request<Diff>(path + '/diff?' + query)))}>差分を比較</button>
              {diff && <a className="button" href={path + '/diff.pdf?' + query}>差分レポートPDF</a>}
            </div>
            {diff && <>
              <div className="actions">{diff.changes.filter(change => change.kind !== 'equal').map(change =>
                <button key={change.index} onClick={() => window.document.getElementById('legal-change-' + change.index)?.scrollIntoView({ block: 'center' })}>変更 {change.index + 1}</button>)}</div>
              <div className="legal-diff legal-diff-labels"><strong>修正前</strong><strong>修正後</strong></div>
              {diff.changes.map(change => <div className={`legal-diff diff-${change.kind}`} key={change.index} id={'legal-change-' + change.index}>
                <div className="diff-before">{change.before}</div><div className="diff-after">{change.after}</div>
              </div>)}
            </>}
          </>}
          {pane === 'history' && <>
            <h3>原本・変更履歴</h3>
            <ul>{detail.originals.map(item => <li key={item.id}>{item.filename} · {item.extraction}
              {' '}<a href={`${path}/originals/${item.id}/download`}>原本</a></li>)}</ul>
            <ul>{detail.history.map(item => <li key={item.id}>{JST(item.created_at)} JST · {item.actor} · {item.action} · {item.detail}</li>)}</ul>
          </>}
        </section>}
      </div>
      </>}
    </>}
  </section>;
}
