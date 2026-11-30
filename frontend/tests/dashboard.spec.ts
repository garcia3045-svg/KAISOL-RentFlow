import { expect, test } from '@playwright/test';

test('registers a monthly import, reviews audit history and exports statements', async ({ page }, testInfo) => {
  await page.goto('/');
  await expect(page.getByRole('heading', { name: '家賃管理ダッシュボード' })).toBeVisible();
  await expect(page.getByText(/300戸・オーナー30名/)).toBeVisible();
  const month = page.getByLabel('対象月');
  await expect(month).toHaveValue('2026-11');
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);

  const ledger = page.getByRole('region', { name: '入金一覧' });
  await expect(ledger.getByRole('row')).toHaveCount(21);
  await page.getByRole('button', { name: '次へ' }).click();
  await expect(page.getByText('21–40 / 300件')).toBeVisible();
  await page.getByRole('searchbox').fill('存在しない架空物件');
  await expect(page.getByText('検索条件に一致する契約はありません。')).toBeVisible();

  const file = page.getByLabel('CSVを選択');
  const fixture = {
    name: `synthetic-${testInfo.project.name}.csv`,
    mimeType: 'text/csv',
    buffer: Buffer.from(`id,date,payer,amount\ntest-${testInfo.project.name},2026-11-28,架空名義-${testInfo.project.name},1234\n`),
  };
  await file.setInputFiles(fixture);
  await expect(page.getByRole('status')).toHaveText(/を登録しました。/);
  await page.getByRole('button', { name: '照合要確認' }).click();
  await expect(page.getByRole('cell', { name: `架空名義-${testInfo.project.name}` })).toBeVisible();

  await file.setInputFiles(fixture);
  await expect(page.getByRole('alert')).toHaveText('登録済みの取引です。');
  await expect(page.getByRole('cell', { name: `架空名義-${testInfo.project.name}` })).toBeVisible();
  await page.getByRole('button', { name: '取り込み履歴' }).click();
  const auditRows = page.getByRole('row').filter({ hasText: fixture.name });
  await expect(auditRows).toHaveCount(2);
  await expect(auditRows.getByText('登録済', { exact: true })).toBeVisible();
  await expect(auditRows.getByText('登録済みの取引', { exact: true })).toBeVisible();

  await month.selectOption('2026-10');
  await expect(page.getByText('この月の取り込み履歴はありません。')).toBeVisible();
  await page.getByRole('button', { name: 'オーナー送金' }).click();
  for (const [label, extension] of [['PDF出力', 'pdf'], ['Excel出力', 'xlsx']]) {
    const download = page.waitForEvent('download');
    await page.getByRole('link', { name: label }).click();
    expect((await download).suggestedFilename()).toBe(`owner-statements-2026-10.${extension}`);
  }
  await page.getByRole('button', { name: '滞納者一覧' }).click();
  const download = page.waitForEvent('download');
  await page.getByRole('button', { name: 'CSV出力' }).click();
  expect((await download).suggestedFilename()).toBe('delinquents-2026-10.csv');
});
