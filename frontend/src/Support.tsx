import { useEffect, useState } from 'react';
import { type Account, post, request } from './api';

const categories = { howto: '操作方法', bug: '不具合報告', request: '機能改善要望' };
const topics = { import: '入金取り込み', statement: '送金明細', contact: '電話対応', other: 'その他' };
const statuses: Record<string, string> = {
  received: '受付済み', answered: '既存機能で案内', grouped: '類似案件に集約', pending: 'CEO承認待ち',
  held: '保留', rejected: '却下', approved: '開発承認済み', development: '開発中（手動記録）',
  qa: 'QA待ち', qa_failed: 'QA不合格', release_review: 'QA合格・リリース判定待ち',
  release_approved: 'リリース可（手動判定）', release_held: 'リリース判定保留',
  resolved: '解決済み', reopened: '再開', message: '返信',
  completed: 'ポータル完了掲示済み',
};
const decisions: Record<string, Record<string, string>> = {
  pending: { approve: '承認', reject: '却下', hold: '保留' },
  held: { approve: '承認', reject: '却下' },
  approved: { development: '開発着手を記録' },
  development: { qa: 'QAへ回す' },
  qa: { release_review: 'QA合格を記録', qa_failed: 'QA不合格を記録' },
  release_review: { release_approved: 'リリース可と記録', release_held: 'リリース判定を保留' },
  release_held: { reconsider_release: '再判定へ回す' },
  release_approved: { completed: 'ポータルに完了を掲示' },
};
const priorities = { low: '低', medium: '中', high: '高' };
const impacts = { single: '単一顧客', multiple: '複数顧客', all: '全顧客' };
type Handoff = { ticket_id: number; product: string; category: string; scope: string; stage: string };
type Ticket = {
  id: number; product: string; customer?: string; category: keyof typeof categories; topic: keyof typeof topics; description: string;
  status: string; parent_status?: string; resolved: boolean;
  messages: { author_type: 'customer' | 'staff' | 'guide'; content: string; created: string }[];
  proposal?: string; priority?: keyof typeof priorities; risk?: keyof typeof priorities; impact?: keyof typeof impacts;
  effort?: number; history: { status: string; actor?: string; created: string }[];
};

const jst = (value: string) => new Date(value.replace(' ', 'T') + 'Z')
  .toLocaleString('ja-JP', { timeZone: 'Asia/Tokyo' });
const authors = { customer: 'お客様', staff: 'サポート担当', guide: 'FAQ・受付案内' };

function Options({ entries }: { entries: Record<string, string> }) {
  return <>{Object.entries(entries).map(([value, label]) => <option key={value} value={value}>{label}</option>)}</>;
}

function Analyze({ ticket, tickets, submit, busy }: {
  ticket: Ticket; tickets: Ticket[]; submit: (values: object) => void; busy: boolean;
}) {
  const [topic, setTopic] = useState(ticket.topic);
  const [category, setCategory] = useState(ticket.category);
  const similar = tickets.filter(other =>
    other.id < ticket.id && other.product === ticket.product && other.category === category && other.topic === topic
    && other.status !== 'grouped');
  return <form className="support-form" onSubmit={event => {
    event.preventDefault();
    const values = Object.fromEntries(new FormData(event.currentTarget));
    submit({ ...values, effort: Number(values.effort), parent: values.parent ? Number(values.parent) : null });
  }}>
    <label>分類<select name="category" value={category} onChange={event => setCategory(event.target.value as Ticket['category'])}><Options entries={categories} /></select></label>
    <label>分野<select name="topic" value={topic} onChange={event => setTopic(event.target.value as Ticket['topic'])}><Options entries={topics} /></select></label>
    <label>既存機能で解決<select name="resolution"><option value="existing">可能 · FAQを案内</option><option value="development">開発が必要</option></select></label>
    <label>優先度<select name="priority" defaultValue="medium"><Options entries={priorities} /></select></label>
    <label>影響範囲<select name="impact"><Options entries={impacts} /></select></label>
    <label>リスク<select name="risk"><Options entries={priorities} /></select></label>
    <label>想定工数（時間）<input name="effort" type="number" min={1} max={160} defaultValue={1} required /></label>
    <label>類似案件<select name="parent" key={category + topic}><option value="">集約しない</option>
      {similar.map(other => <option key={other.id} value={other.id}>#{other.id} · {statuses[other.status]}</option>)}
    </select></label>
    <label className="support-wide">改善提案<textarea name="proposal" maxLength={1000} /></label>
    <button className="primary" disabled={busy}>分析を保存</button>
  </form>;
}

export function Support({ account }: { account: Account }) {
  const [open, setOpen] = useState(false);
  const [consoleMode, setConsoleMode] = useState(false);
  const [tickets, setTickets] = useState<Ticket[]>([]);
  const [resolvedFilter, setResolvedFilter] = useState('all');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const [handoff, setHandoff] = useState<Handoff | null>(null);
  const staff = account.role === 'admin' || account.role === 'support';
  useEffect(() => {
    if (!open) return;
    void request<Ticket[]>('/api/support/tickets').then(setTickets).catch(cause => setError(cause.message));
  }, [open]);
  async function submit(path: string, body: object) {
    setBusy(true); setError(''); setMessage('');
    try {
      setTickets(await post<Ticket[]>(path, body));
      setMessage('更新しました。');
      setHandoff(null);
      return true;
    } catch (cause) {
      setError((cause as Error).message);
      return false;
    } finally { setBusy(false); }
  }
  const displayed = tickets.filter(ticket =>
    (consoleMode || !ticket.customer || ticket.customer === account.username)
    && (resolvedFilter === 'all' || ticket.resolved === (resolvedFilter === 'resolved')));

  return <>
    <button className="primary support-launch" aria-expanded={open} onClick={() => { if (open) setConsoleMode(false); setOpen(!open); }}>
      {open ? 'サポートを閉じる' : 'サポート'}
    </button>
    {open && <section className={`support-window ${consoleMode ? 'support-console' : ''}`} aria-label="KAISOL サポート">
      <div className="support-header"><div className="support-heading"><h2>{consoleMode ? (account.role === 'admin' ? 'CEO 承認ダッシュボード' : 'CS 管理画面') : 'KAISOL サポート'}</h2>
        {staff && <button onClick={() => setConsoleMode(!consoleMode)}>{consoleMode ? 'サポートに戻る' : '管理画面'}</button>}
      </div>
      <p className="support-mode">FAQ案内 · AI、GitHub連携、自動開発は未接続</p></div>
      {error && <p role="alert" className="error">{error}</p>}
      {message && <p role="status" className="success">{message}</p>}
      {!consoleMode && <form className="support-form" onSubmit={async event => {
        event.preventDefault();
        const form = event.currentTarget;
        const values = Object.fromEntries(new FormData(form));
        if (await submit('/api/support/tickets', { ...values, product: 'rentflow' })) form.reset();
      }}>
        <label>問い合わせ種別<select name="category"><Options entries={categories} /></select></label>
        <label>分野<select name="topic"><Options entries={topics} /></select></label>
        <label className="support-wide">内容（架空データのみ）<textarea name="description" required maxLength={1000} /></label>
        <button className="primary" disabled={busy}>問い合わせを送信</button>
      </form>}
      {consoleMode && <div className="support-kpis">
        <div>承認待ち <strong>{tickets.filter(ticket => ticket.status === 'pending').length}</strong></div>
        <div>保留 <strong>{tickets.filter(ticket => ticket.status === 'held').length}</strong></div>
        <div>QA・判定待ち <strong>{tickets.filter(ticket => ['qa', 'release_review'].includes(ticket.status)).length}</strong></div>
      </div>}
      <div className="toolbar"><h3>{consoleMode ? '案件一覧' : '問い合わせ履歴'}</h3>
        <label>解決状況 <select aria-label="解決状況" value={resolvedFilter} onChange={event => setResolvedFilter(event.target.value)}>
          <option value="all">すべて</option><option value="unresolved">未解決</option><option value="resolved">解決済み</option>
        </select></label>
      </div>
      {!displayed.length && <p>問い合わせはありません。</p>}
      {displayed.map(ticket => <details key={ticket.id} className="support-ticket">
        <summary>#{ticket.id} · {ticket.product} · {categories[ticket.category]} · {statuses[ticket.parent_status ?? ticket.status]} · {ticket.resolved ? '解決済み' : '未解決'}</summary>
        <ol className="chat-thread" aria-label="会話履歴">{ticket.messages.map((item, index) =>
          <li key={index} className={`chat-message chat-${item.author_type}`}>
            <small>{authors[item.author_type]} · {jst(item.created)} JST</small><p>{item.content}</p>
          </li>)}</ol>
        {!consoleMode && (ticket.parent_status ?? ticket.status) === 'completed' && <p className="success">この案件の対応が完了しました。</p>}
        {!ticket.resolved && <form className="support-form" onSubmit={async event => {
          event.preventDefault();
          const form = event.currentTarget;
          const content = new FormData(form).get('content');
          if (await submit(`/api/support/tickets/${ticket.id}/conversation`, { content, staff_view: consoleMode })) form.reset();
        }}>
          <label className="support-wide">返信（架空データのみ）<textarea name="content" required maxLength={1000} /></label>
          <button className="primary" disabled={busy}>返信を送信</button>
        </form>}
        <button disabled={busy} onClick={() => void submit(`/api/support/tickets/${ticket.id}/conversation`,
          { resolved: !ticket.resolved, staff_view: consoleMode })}>{ticket.resolved ? '問い合わせを再開' : '解決済みにする'}</button>
        {consoleMode && ticket.proposal && <div><strong>改善提案</strong><p>{ticket.proposal}</p>
          <p>優先度 {ticket.priority && priorities[ticket.priority]} · 影響 {ticket.impact && impacts[ticket.impact]} · リスク {ticket.risk && priorities[ticket.risk]} · {ticket.effort} 時間</p>
        </div>}
        {consoleMode && account.role === 'support' && ['received', 'held'].includes(ticket.status)
          && <Analyze ticket={ticket} tickets={tickets} busy={busy} submit={values => void submit(`/api/support/tickets/${ticket.id}/analysis`, values)} />}
        {consoleMode && account.role === 'admin' && <div className="actions">
          {Object.entries(decisions[ticket.status] ?? {}).map(([action, label]) => <button key={action} disabled={busy}
            onClick={() => void submit(`/api/support/tickets/${ticket.id}/decision`, { action })}>{label}</button>)}
        </div>}
        {consoleMode && account.role === 'admin' && ['approved', 'development', 'qa', 'release_review',
          'release_approved', 'release_held', 'completed'].includes(ticket.status) && <>
          <button onClick={() => {
            setError('');
            void request<Handoff>(`/api/support/tickets/${ticket.id}/handoff`)
              .then(setHandoff).catch(cause => setError(cause.message));
          }}>ローカル開発タスクを確認</button>
          {handoff?.ticket_id === ticket.id && <p className="support-faq">
            開発タスク #{handoff.ticket_id} · {handoff.product} · {topics[handoff.scope as keyof typeof topics]} · {statuses[handoff.stage]}
          </p>}
        </>}
        {consoleMode && <ul>{ticket.history.map((event, index) => <li key={index}>{statuses[event.status]} · {jst(event.created)} JST{consoleMode && event.actor && ` · ${event.actor}`}</li>)}</ul>}
      </details>)}
    </section>}
  </>;
}
