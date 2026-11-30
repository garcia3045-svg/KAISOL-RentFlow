export function MonthlyCollectionChart({ daily, expected }: { daily: number[]; expected: number }) {
  const collected = daily.reduce((sum, amount) => sum + amount, 0);
  const rate = expected ? collected / expected * 100 : 0;
  const yen = (amount: number) => '¥' + amount.toLocaleString('ja-JP');
  return (
      <section className="collection collection-chart">
        <div className="chart-heading"><div><strong>月次入金進捗</strong><small>照合済入金の累計 / 請求総額</small></div>
          <b className="collectiontotal">{rate.toFixed(1)}%</b></div>
        <div className="chart-bars" role="img" aria-label={`基準日の入金率 ${rate.toFixed(1)}%、入金累計 ${yen(collected)}`}>
          {daily.map((_, index) => {
            const total = daily.slice(0, index + 1).reduce((sum, amount) => sum + amount, 0);
            return <span key={index} title={`${index + 1}日: ${yen(total)}`}
              style={{ height: `${expected ? total / expected * 100 : 0}%` }} />;
          })}
        </div>
        <div className="chart-axis"><span>1日</span>
          {daily.length > 2 && <span>{Math.ceil(daily.length / 2)}日</span>}
          {daily.length > 1 && <span>{daily.length}日</span>}
        </div>
      </section>
  );
}
