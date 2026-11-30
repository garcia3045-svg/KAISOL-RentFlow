import { readFile } from 'node:fs/promises';
import { expect, test, type Download, type Page } from '@playwright/test';

async function login(page: Page, role: 'admin' | 'accounting' | 'reviewer' | 'cs') {
  await page.getByLabel('ユーザー名').fill(`demo-${role}`);
  await page.getByLabel('パスワード').fill(process.env[`RENTFLOW_SALES_TEST_${role.toUpperCase()}`]!);
  await page.getByRole('button', { name: 'ログイン' }).click();
}
async function logout(page: Page) {
  const close = page.getByRole('button', { name: 'サポートを閉じる' });
  if (await close.isVisible()) await close.click();
  await page.getByRole('button', { name: 'ログアウト' }).click();
  await expect(page.getByLabel('ユーザー名')).toBeVisible();
}
function getDownload(page: Page, action: () => Promise<void>): Promise<Download> {
  return Promise.all([page.waitForEvent('download'), action()]).then(([download]) => download);
}

test('walks the sales presentation from bank reconciliation to an approved development task', async ({ page }, info) => {
  await page.goto('/');
  await login(page, 'accounting');
  await expect(page.getByText('営業デモ · 架空データ')).toBeVisible();
  await expect(page.getByText(/300戸・オーナー30名/)).toBeVisible();
  await expect(page.getByRole('progressbar', { name: '入金率' })).toBeVisible();
  const monthSelect = page.getByLabel('対象月');
  await expect(monthSelect.locator('option')).toHaveCount(3);
  const today = new Date(Date.now() + 9 * 3600 * 1000).toISOString().slice(0, 10);
  await expect(monthSelect).toHaveValue(today.slice(0, 7));
  await expect(page.getByText(new RegExp(`基準日 ${today}`))).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  const workspace = await page.locator('.workspace-content').boundingBox();
  const support = await page.getByRole('button', { name: 'サポート', exact: true }).boundingBox();
  expect(support!.y).toBeGreaterThanOrEqual(workspace!.y + workspace!.height);
  const images = process.env.RENTFLOW_DOC_SCREENSHOTS;
  if (images) await page.screenshot({ path: `${images}/ux-${info.project.name}.png`, scale: 'css' });
  if (info.project.name === 'tablet') return;

  const index = info.project.name === 'desktop' ? 1 : 2;
  const month = await monthSelect.locator('option').nth(index).getAttribute('value') as string;
  await monthSelect.selectOption(month);
  await page.getByRole('button', { name: '銀行明細を取り込む' }).click();
  await expect(page.getByRole('dialog')).toContainText(`対象月 ${month}`);
  const sample = await getDownload(page, () => page.getByRole('link', { name: '対象月のサンプルCSV' }).click());
  expect(sample.suggestedFilename()).toBe(`rentflow-sample-${month}.csv`);
  await page.getByLabel('CSV・Excelを選択').setInputFiles({
    name: sample.suggestedFilename(),
    mimeType: 'text/csv',
    buffer: await readFile(await sample.path()),
  });
  await expect(page.getByRole('heading', { name: '取り込み前の確認' })).toBeVisible();
  if (images && info.project.name === 'desktop') {
    await page.screenshot({ path: `${images}/ux-import-desktop.png`, scale: 'css' });
  }
  await page.getByRole('button', { name: '明細を取り込む', exact: true }).click();
  await expect(page.getByRole('status')).toContainText('を登録しました');
  await page.getByRole('searchbox').fill('高橋');
  const matched = page.getByRole('row').filter({ hasText: '高橋' });
  await expect(matched.getByText('入金済', { exact: true })).toBeVisible();
  await page.getByRole('button', { name: '滞納者一覧' }).click();
  await page.getByRole('searchbox').fill('佐藤');
  const late = page.getByRole('checkbox', { name: /佐藤.*の電話対応済み/ });
  await late.click();
  await expect(late).toBeChecked();
  await page.getByText('対応履歴', { exact: true }).click();
  await expect(page.getByText(/対応済み · デモ経理担当/)).toBeVisible();
  await page.getByRole('button', { name: 'オーナー送金' }).click();
  await page.getByRole('button', { name: '青山レジデンスを確認へ回す' }).click();
  await expect(page.getByRole('row').filter({ hasText: '青山レジデンス' }).getByText('確認待ち', { exact: true })).toBeVisible();
  await logout(page);
  await login(page, 'reviewer');
  await monthSelect.selectOption(month);
  await page.getByRole('button', { name: /^承認待ち/ }).click();
  await page.getByRole('button', { name: '青山レジデンスを承認' }).click();
  await page.getByLabel('承認待ちのみ').uncheck();
  page.once('dialog', dialog => dialog.accept());
  await page.getByRole('button', { name: '青山レジデンスを確定' }).click();
  for (const [name, extension] of [['確定済 PDF出力', 'pdf'], ['確定済 Excel出力', 'xlsx']]) {
    const file = await getDownload(page, () => page.getByRole('link', { name }).click());
    expect(file.suggestedFilename()).toBe(`owner-statements-${month}.${extension}`);
  }

  const description = `架空の改善要望：月別の確認通知（${info.project.name}）`;
  await page.getByRole('button', { name: 'サポート', exact: true }).click();
  const portal = page.getByRole('region', { name: 'KAISOL サポート' });
  for (const [category, text] of [
    ['howto', `架空の操作質問（${info.project.name}）`],
    ['bug', `架空の不具合 <b>表示例</b>（${info.project.name}）`],
    ['request', description],
  ]) {
    await portal.getByLabel('問い合わせ種別').selectOption(category);
    await portal.getByLabel('内容（架空データのみ）').fill(text);
    await portal.getByRole('button', { name: '問い合わせを送信' }).click();
    await expect(portal.locator('details').filter({ hasText: text }).locator('summary')).toContainText('受付済み');
  }
  await expect(portal.getByText(/対象月を選び、取引ID/).first()).toBeVisible();
  const bug = portal.locator('details').filter({ hasText: `<b>表示例</b>（${info.project.name}）` });
  await bug.locator('summary').click();
  await expect(bug.getByText(/<b>表示例<\/b>/)).toBeVisible();
  await expect(bug.locator('b')).toHaveCount(0);
  await logout(page);
  await login(page, 'cs');
  await page.getByRole('button', { name: 'サポート', exact: true }).click();
  await portal.getByRole('button', { name: '管理画面' }).click();
  const inquiry = portal.locator('details').filter({ hasText: description });
  await inquiry.locator('summary').click();
  await inquiry.getByLabel('既存機能で解決').selectOption('development');
  await inquiry.getByLabel('改善提案').fill('架空の確認通知を検討する');
  await inquiry.getByRole('button', { name: '分析を保存' }).click();
  await expect(inquiry.locator('summary')).toContainText('CEO承認待ち');
  await logout(page);
  await login(page, 'admin');
  await page.getByRole('button', { name: 'サポート', exact: true }).click();
  await portal.getByRole('button', { name: '管理画面' }).click();
  await inquiry.locator('summary').click();
  await inquiry.getByRole('button', { name: '承認', exact: true }).click();
  await inquiry.getByRole('button', { name: 'ローカル開発タスクを確認' }).click();
  await expect(inquiry.getByText(/開発タスク #\d+/)).toBeVisible();
  await expect(portal.getByText(/AI、GitHub連携、自動開発は未接続/)).toBeVisible();
  if (images && info.project.name === 'desktop') {
    await page.screenshot({ path: `${images}/ux-ceo-desktop.png`, scale: 'css' });
  }
});
