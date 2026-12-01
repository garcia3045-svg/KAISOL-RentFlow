import type { ReactNode } from 'react';
import { Icon } from './Icons';

export type CollectFilter = 'overdue' | 'sms-wait' | 'letter-wait' | 'manual-wait';
export type CollectQueueRow = {
  status: string; route: string; handled: boolean; letters: { state: string } | null;
  sms: { stage: string }[];
};
export function inCollectQueue(row: CollectQueueRow, filter: CollectFilter, stage = 'first') {
  return row.status === 'overdue' && (
    filter === 'overdue' ||
    (filter === 'sms-wait' && row.route === 'sms' && !row.sms.some(item => item.stage === stage)) ||
    (filter === 'letter-wait' && row.route === 'letter' && !row.letters) ||
    (filter === 'manual-wait' && row.route === 'manual' && !row.handled)
  );
}

export type LegalQueue = 'create' | 'review' | 'changes' | 'finalize' | 'schedule';
export const legalLabels: Record<LegalQueue, string> = {
  create: '書類作成待ち', review: '書類審査待ち', changes: '修正依頼', finalize: '最終承認待ち', schedule: '契約・決済・引渡予定',
};
export type CaseSummary = {
  id: number; title: string; property: string; progress: string;
  contract_date: string | null; settlement_date: string | null; delivery_date: string | null;
  documents: { kind: string; status: string }[];
};
export function caseQueue(row: CaseSummary, month: string): LegalQueue[] {
  if (row.progress === '完了') return [];
  const result: LegalQueue[] = [];
  if (['contract', 'disclosure'].some(kind => !row.documents.some(document => document.kind === kind))) result.push('create');
  if (row.documents.some(document => document.status === 'pending')) result.push('review');
  if (row.documents.some(document => document.status === 'changes')) result.push('changes');
  if (row.documents.some(document => document.status === 'approved')) result.push('finalize');
  if ([row.contract_date, row.settlement_date, row.delivery_date].some(date => date?.startsWith(month))) result.push('schedule');
  return result;
}

export type Task = { title: string; count: number | undefined; select: () => void };
export function TaskGroup({ title, tasks }: { title: string; tasks: Task[] }) {
  return <section className="queue-group" aria-label={title}>
    <h3>{title}</h3>
    {tasks.map(task => <button key={task.title} className="queue-row" onClick={task.select}>
      <span>{task.title}</span><strong className={(task.count ?? 0) > 0 ? 'queue-count waiting' : 'queue-count'}>
        {task.count ?? '—'}</strong><Icon name="arrow" />
    </button>)}
  </section>;
}

export function MetricStrip({ items }: { items: [string, ReactNode][] }) {
  return <dl className="workspace-metrics">{items.map(([label, value]) =>
    <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl>;
}

export function CaseList({ rows, month, select, queue }: {
  rows: CaseSummary[]; month: string; select: (id: number) => void; queue?: LegalQueue;
}) {
  const visible = queue ? rows.filter(row => caseQueue(row, month).includes(queue)) : rows;
  return <section className="queue-group case-list" aria-label="売買案件一覧">
    <h2>{queue ? legalLabels[queue] : '売買案件'} <small>{visible.length}件</small></h2>
    {!visible.length && <p className="empty">対象案件はありません。</p>}
    {visible.map(row => <button key={row.id} className="queue-row case-row" onClick={() => select(row.id)}>
      <span><strong>{row.title}</strong><small>{row.property || '物件未登録'}</small></span>
      <span>{row.progress}<small>{caseQueue(row, month).map(item => legalLabels[item]).join(' · ') || '対応予定なし'}</small>
        {queue === 'schedule' && <small>契約 {row.contract_date || '未定'} · 決済 {row.settlement_date || '未定'} · 引渡 {row.delivery_date || '未定'}</small>}</span>
      <Icon name="arrow" />
    </button>)}
  </section>;
}
