import { useEffect, useState } from 'react';
import { request } from './api';

type Candidate = { id: string; name: string; room: string; property: string };
export type PaperPayment = { reference: string; received: string; amount: number; unit_id: string };

export function PaperEntry({ month, busy, submit, onDirty }: {
  month: string; busy: boolean; onDirty: (dirty: boolean) => void; submit: (payment: PaperPayment) => Promise<boolean>;
}) {
  const [term, setTerm] = useState('');
  const [candidates, setCandidates] = useState<Candidate[]>([]);
  const [selected, setSelected] = useState<Candidate | null>(null);
  const [reference, setReference] = useState('');
  const [received, setReceived] = useState(month + '-01');
  const [amount, setAmount] = useState('');
  const [review, setReview] = useState(false);
  const [error, setError] = useState('');
  useEffect(() => {
    if (!term.trim() || selected) return;
    const controller = new AbortController();
    const timer = window.setTimeout(() => {
      void request<Candidate[]>(`/api/months/${month}/paper-candidates?q=${encodeURIComponent(term)}`, { signal: controller.signal })
        .then(setCandidates).catch(cause => { if (!controller.signal.aborted) setError(String(cause.message)); });
    }, 220);
    return () => { window.clearTimeout(timer); controller.abort(); };
  }, [term, selected, month]);

  useEffect(() => {
    onDirty(Boolean(term || reference || amount || selected || received !== month + '-01'));
  }, [onDirty, term, reference, amount, selected, received, month]);

  return <section className="panel paper-panel" aria-label="紙明細の手入力">
    <h2>手入力フォーム</h2>
    <p>紙の控えや画像PDFは、原本を確認して日付・金額・入居者を入力してください。OCRは未接続です。</p>
    {review && selected ? <div className="paper-review">
      <h2>登録内容の確認</h2>
      <p>{selected.property} {selected.room}号室 · {selected.name}</p>
      <p>{reference} · {received} · ¥{Number(amount).toLocaleString('ja-JP')}</p>
      <div className="actions">
        <button disabled={busy} onClick={() => setReview(false)}>修正する</button>
        <button disabled={busy} className="primary" onClick={async () => {
          if (await submit({ reference, received, amount: Number(amount), unit_id: selected.id })) {
            setReview(false); setSelected(null); setTerm(''); setCandidates([]); setReference(''); setAmount(''); setReceived(month + '-01');
          }
        }}>入金を登録</button>
      </div>
    </div> : <form onSubmit={event => { event.preventDefault(); if (selected) setReview(true); }}>
      <div className="paper-fields">
        <label>取引ID<input required pattern="[a-zA-Z0-9._\-]+" maxLength={100} value={reference}
          onChange={event => setReference(event.target.value)} /></label>
        <label>入金日<input type="date" required value={received} onChange={event => setReceived(event.target.value)} /></label>
        <label>入金額（円）<input type="number" min={1} max={100000000} required value={amount} onChange={event => setAmount(event.target.value)} /></label>
        <label>入居者候補<input type="search" value={term} onChange={event => {
          setTerm(event.target.value); setCandidates([]); setSelected(null); setError('');
        }} placeholder="氏名・物件・部屋" /></label>
      </div>
      {error && <p role="alert">{error}</p>}
      {selected && <p>選択済み · {selected.property} {selected.room}号室 · {selected.name}</p>}
      {!selected && candidates.length > 0 && <div className="actions">
        {candidates.map(candidate => <button key={candidate.id} type="button" onClick={() => setSelected(candidate)}>
          {candidate.name} · {candidate.property} {candidate.room}号室
        </button>)}
      </div>}
      <button type="submit" className="primary" disabled={!selected || busy}>入力内容を確認</button>
    </form>}
  </section>;
}
