import { useEffect, useState } from 'react';
import { request } from './api';

const groups = { master: 'マスター', bank: '入金・照合', collect: '督促', owner: '送金・明細書', legal: '契約・審査' } as const;
type Stage = keyof typeof groups;
type Session = { elapsed: Partial<Record<Stage, number>>; baseline: string; running?: { stage: Stage; time: number } };
type Report = { counts: Record<string, number>; timings: { section: Stage; requests: number; total_ms: number; failures: number }[] };
const labels: Record<string, string> = {
  master_rows: 'マスター取込行数', bank_rows: '銀行取込件数', auto_matches: '自動照合', pending: '現在の要確認',
  manual_corrections: '手動照合の記録', paper_entries: '紙の入金登録', letters: '督促状の生成', owner_documents: 'オーナー向け出力ファイル（全月）',
  legal_findings: '最新版の指摘', legal_repairs: '個別修正候補の採用',
};
const seconds = (ms: number) => (ms / 1000).toFixed(1) + '秒';

export function AobaReport({ month, username }: { month: string; username: string }) {
  const key = `rentflow.aoba.timer.${location.port}.${username}`;
  const [session, setSession] = useState<Session>(() => {
    const value = sessionStorage.getItem(key);
    return value ? JSON.parse(value) : { elapsed: {}, baseline: '' };
  });
  const [stage, setStage] = useState<Stage>('master');
  const [data, setData] = useState<Report>();
  const [error, setError] = useState('');
  const [reload, setReload] = useState(0);
  useEffect(() => { sessionStorage.setItem(key, JSON.stringify(session)); }, [key, session]);
  useEffect(() => {
    const controller = new AbortController();
    setError('');
    request<Report>(`/api/aoba/report/${month}`, { signal: controller.signal }).then(setData).catch(cause => {
      if (!controller.signal.aborted) setError(cause.message);
    });
    return () => controller.abort();
  }, [month, reload]);
  const human = Object.values(session.elapsed).reduce((total, elapsed) => total + (elapsed ?? 0), 0);
  const measured = Object.keys(session.elapsed).length > 0;
  const baseline = Number(session.baseline) * 60_000;
  const comparison = measured && baseline > 0 && !session.running;
  return <section className="owner-settings-form aoba-report">
    <h2>青葉デモの業務レポート</h2>
    <div className="actions report-controls"><button onClick={() => setReload(value => value + 1)}>集計を更新</button>
      <button onClick={() => window.print()}>印刷</button></div>
    <p>サーバー処理はアプリが受け付けたリクエストの実測です。操作時間は担当者が開始・停止した区間で、画面の待ち時間を含みます。</p>
    {error && <p role="alert" className="error">{error}</p>}
    {data && <dl className="operation-fields">{Object.entries(data.counts).map(([key, count]) =>
      <div key={key}><dt>{labels[key]}</dt><dd>{count}件</dd></div>)}</dl>}
    <h3>担当者の操作時間</h3>
    <div className="actions report-controls">
      <label>業務 <select value={session.running?.stage ?? stage} disabled={Boolean(session.running)}
        onChange={event => setStage(event.target.value as Stage)}>{Object.entries(groups).map(([name, label]) =>
          <option key={name} value={name}>{label}</option>)}</select></label>
      {session.running ? <button className="primary" onClick={() => {
        const running = session.running!;
        setSession({ ...session, running: undefined,
          elapsed: { ...session.elapsed, [running.stage]: (session.elapsed[running.stage] ?? 0) + Math.max(0, Date.now() - running.time) } });
      }}>計測を停止</button> : <button className="primary" onClick={() =>
        setSession({ ...session, running: { stage, time: Date.now() } })}>計測を開始</button>}
      <button onClick={() => { if (window.confirm('このタブの操作時間と従来時間を消去しますか？')) setSession({ elapsed: {}, baseline: '' }); }}>操作計測をリセット</button>
    </div>
    {session.running && <p role="status">{groups[session.running.stage]}の操作時間を計測中</p>}
    <div className="tablewrap"><table>
      <thead><tr><th>業務</th><th>サーバー処理</th><th>リクエスト / 失敗</th><th>担当者の操作</th></tr></thead>
      <tbody>{(Object.keys(groups) as Stage[]).map(name => {
        const timing = data?.timings.find(row => row.section === name);
        return <tr key={name}><th scope="row">{groups[name]}</th><td>{timing ? seconds(timing.total_ms) : '未計測'}</td>
          <td>{timing ? `${timing.requests} / ${timing.failures}` : '—'}</td>
          <td>{session.elapsed[name] === undefined ? '未計測' : seconds(session.elapsed[name]!)}</td></tr>;
      })}</tbody>
    </table></div>
    <label>同じ作業範囲の従来時間（分・任意）<input type="number" min="0" step="any" value={session.baseline}
      onChange={event => setSession({ ...session, baseline: event.target.value })} /></label>
    <p>{comparison ? `計測済み操作 ${seconds(human)} · 削減 ${seconds(baseline - human)} · ${((baseline - human) / baseline * 100).toFixed(1)}%`
      : '停止済みの操作計測と従来時間を入力すると比較できます。'}</p>
  </section>;
}
