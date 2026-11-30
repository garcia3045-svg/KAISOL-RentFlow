import { expect, test } from '@playwright/test';

test('reviews a synthetic import and preserves the last result after an error', async ({ page }) => {
  await page.goto('/');
  await expect(page.getByRole('heading', { name: '家賃管理ダッシュボード' })).toBeVisible();
  await expect(page.getByRole('heading', { name: '¥297,000' })).toBeVisible();

  const file = page.getByLabel('CSVを選択');
  await file.setInputFiles({
    name: 'synthetic.csv',
    mimeType: 'text/csv',
    buffer: Buffer.from('id,date,payer,amount\ndemo,2026-11-28,架空名義,1234\n'),
  });

  await page.getByRole('button', { name: '照合要確認' }).click();
  await expect(page.getByRole('cell', { name: '架空名義' })).toBeVisible();
  await expect(page.getByRole('cell', { name: '¥1,234' })).toBeVisible();

  await file.setInputFiles({
    name: 'invalid.csv', mimeType: 'text/csv', buffer: Buffer.from('date,amount\n'),
  });
  await expect(page.getByRole('alert')).toBeVisible();
  await expect(page.getByRole('cell', { name: '架空名義' })).toBeVisible();

  await page.getByRole('button', { name: 'サンプルに戻す' }).click();
  await page.getByRole('button', { name: '滞納者一覧' }).click();
  await expect(page.getByRole('row')).toHaveCount(3);
  const download = page.waitForEvent('download');
  await page.getByRole('button', { name: 'CSV出力' }).click();
  expect((await download).suggestedFilename()).toBe('delinquents.csv');
});
