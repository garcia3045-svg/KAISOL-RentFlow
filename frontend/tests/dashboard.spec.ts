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
  const customMapping = testInfo.project.name === 'desktop';
  if (customMapping) {
    await page.getByText('CSVの列名を指定', { exact: true }).click();
    await page.getByLabel('取引ID列').fill('受付番号');
    await page.getByText('CSVの列名を指定', { exact: true }).click();
  }
  const fixture = {
    name: `synthetic-${testInfo.project.name}.csv`,
    mimeType: 'text/csv',
    buffer: Buffer.from(`${customMapping ? '受付番号' : 'id'},date,payer,amount\ntest-${testInfo.project.name},2026-11-28,架空名義-${testInfo.project.name},1234\n`),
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

  const screenshotPath = process.env.RENTFLOW_SCREENSHOTS;
  if (screenshotPath) {
    await page.evaluate(() => window.scrollTo(0, 0));
    await page.screenshot({ path: `${screenshotPath}/dashboard-${testInfo.project.name}.png`, scale: 'css' });
  }

  const reviewMonth = testInfo.project.name === 'mobile' ? '2026-09' : '2026-10';
  await month.selectOption(reviewMonth);
  await expect(page.getByText('この月の取り込み履歴はありません。')).toBeVisible();
  await expect(page.getByRole('img', { name: /月末の入金率/ })).toBeVisible();
  await page.getByRole('button', { name: '送金明細を開く' }).click();
  await expect(page.getByRole('link', { name: /確定済 PDF出力/ })).toHaveCount(0);
  await page.getByRole('button', { name: '青山レジデンスを確認へ回す' }).click();
  await page.getByRole('button', { name: '桜ハイツを確認へ回す' }).click();
  await expect(page.locator('.approval-card strong')).toHaveText('2 件');
  if (screenshotPath) {
    await page.getByRole('heading', { name: 'オーナー送金予定' }).evaluate(element => element.scrollIntoView({ block: 'start' }));
    await page.screenshot({ path: `${screenshotPath}/approvals-${testInfo.project.name}.png`, scale: 'css' });
  }
  await page.getByLabel('操作担当（デモ）').selectOption('demo-reviewer');
  await page.getByLabel('確認待ちをすべて選択').check();
  await page.getByRole('button', { name: '選択した 2 件を一括承認' }).click();
  const first = page.getByRole('row').filter({ hasText: '青山レジデンス' });
  await expect(first.getByText('承認済み', { exact: true })).toBeVisible();
  await first.getByText('変更履歴').click();
  await expect(first.getByText(/確認待ち → 承認済み · デモ承認担当/)).toBeVisible();
  page.once('dialog', dialog => dialog.accept());
  await page.getByRole('button', { name: '青山レジデンスを確定' }).click();
  for (const [label, extension] of [['確定済 PDF出力', 'pdf'], ['確定済 Excel出力', 'xlsx']]) {
    const download = page.waitForEvent('download');
    await page.getByRole('link', { name: label }).click();
    expect((await download).suggestedFilename()).toBe(`owner-statements-${reviewMonth}.${extension}`);
  }
  await page.getByRole('button', { name: '滞納者一覧' }).click();
  const download = page.waitForEvent('download');
  await page.getByRole('button', { name: 'CSV出力' }).click();
  expect((await download).suggestedFilename()).toBe(`delinquents-${reviewMonth}.csv`);
  const contact = page.getByRole('checkbox', { name: /の電話対応済み/ }).first();
  const contactLabel = await contact.getAttribute('aria-label');
  await contact.click();
  await expect(page.getByText('電話対応を記録しました。')).toBeVisible();
  await expect(contact).toBeChecked();
  await page.reload();
  await page.getByLabel('対象月').selectOption(reviewMonth);
  await page.getByRole('button', { name: '滞納者一覧' }).click();
  await expect(page.getByRole('checkbox', { name: contactLabel! })).toBeChecked();
});
