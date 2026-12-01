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
  if (await page.getByRole('button', { name: 'ユーザーメニュー' }).isVisible()) {
    await page.getByRole('button', { name: 'ユーザーメニュー' }).click();
  }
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
  if (images) await page.screenshot({ path: `${images}/operations-${info.project.name}.png`, scale: 'css' });
  const redesign = process.env.RENTFLOW_REDESIGN_SCREENSHOTS;
  async function capture(name: string, all = false, focus?: string) {
    if (!redesign || (!all && info.project.name !== 'desktop')) return;
    await page.locator('.workspace-content').evaluate(element => element.scrollTo(0, 0));
    if (focus) await page.locator(focus).evaluate(element => element.scrollIntoView({ block: 'center' }));
    await page.screenshot({ path: `${redesign}/${name}.png`, scale: 'css', animations: 'disabled' });
  }
  await expect(page.getByRole('button', { name: /^SMS督促待ち/ }).locator('strong')).toHaveText(/^\d+$/);
  await capture(info.project.name === 'desktop' ? '01-rental-home' : info.project.name === 'mobile' ? '09-rental-mobile' : '10-rental-tablet', true);
  const currentMonth = today.slice(0, 7);
  const collectMonth = await monthSelect.locator('option').nth(info.project.name === 'desktop' ? 1 : 2).getAttribute('value');
  await monthSelect.selectOption(collectMonth!);
  const smsQueue = page.getByRole('button', { name: /^SMS督促待ち/ });
  await expect(smsQueue.locator('strong')).toHaveText(/^\d+$/);
  const smsCount = Number(await smsQueue.locator('strong').textContent());
  await smsQueue.click();
  await expect(page.getByLabel('督促対象', { exact: true })).toHaveValue('sms-wait');
  await expect(page.getByRole('heading', { name: 'RentFlow Collect' })).toBeVisible();
  await expect(page.getByRole('searchbox', { name: '督促対象を検索' })).toBeVisible();
  await capture('04-collections');
  await page.getByRole('searchbox', { name: '督促対象を検索' }).fill('佐藤');
  const collectRow = page.getByRole('row').filter({ hasText: '佐藤' });
  await collectRow.getByRole('button', { name: 'SMSプレビュー', exact: true }).click();
  const mock = page.getByRole('region', { name: 'SMS模擬送信プレビュー' });
  await expect(mock.getByText(/想定.*通/)).toBeVisible();
  if (info.project.name === 'desktop') {
    await mock.getByRole('button', { name: '確認して模擬送信' }).click();
    await expect(page.getByText(/模擬処理 1件/)).toBeVisible();
    await page.getByRole('button', { name: 'ホーム', exact: true }).click();
    await expect(smsQueue.locator('strong')).toHaveText(String(smsCount - 1));
  } else {
    await mock.getByRole('button', { name: 'プレビューを閉じる' }).click();
  }
  await page.getByRole('button', { name: '売買・契約', exact: true }).click();
  await expect(page.getByRole('heading', { name: '売買・契約ダッシュボード' })).toBeVisible();
  const cases = page.getByRole('region', { name: '売買案件一覧' });
  await expect(cases.getByRole('button').first()).toBeVisible();
  await capture('02-sales-home');
  await cases.getByRole('button').first().click();
  await expect(page.getByRole('button', { name: '契約書類を開く' })).toBeVisible();
  await capture('06-case-detail');
  await page.getByRole('button', { name: '契約書類を開く' }).click();
  await expect(page.getByRole('textbox', { name: '書類本文' })).toHaveValue(/28000000/);
  await capture('07-contract-editor');
  await page.getByRole('button', { name: '差分比較', exact: true }).click();
  await page.getByLabel('修正前').selectOption({ label: '版 1' });
  await page.getByLabel('修正後').selectOption({ label: '版 2' });
  await page.getByRole('button', { name: '差分を比較', exact: true }).click();
  await expect(page.locator('.diff-replace')).toContainText('27500000');
  await expect(page.locator('.diff-replace')).toContainText('28000000');
  await capture('08-contract-diff', false, '.diff-replace');
  await page.getByRole('button', { name: '賃貸管理', exact: true }).click();
  await page.getByRole('button', { name: '入金', exact: true }).click();
  await monthSelect.selectOption(currentMonth);
  await expect(page.getByRole('region', { name: '入金一覧' })).toBeVisible();
  await capture('03-payments');
  if (info.project.name === 'tablet') {
    await monthSelect.selectOption(await monthSelect.locator('option').nth(1).getAttribute('value') as string);
    await page.getByRole('button', { name: '送金', exact: true }).click();
    await page.getByRole('button', { name: 'オーナー向け明細書', exact: true }).click();
    await page.getByRole('button', { name: /D30.*の明細書を開く/ }).click();
    await page.getByRole('button', { name: '明細書をプレビュー' }).click();
    const preview = page.getByRole('article', { name: 'オーナー向けプレビュー' });
    await expect(preview.getByRole('heading', { name: '賃料送金明細書' })).toBeVisible();
    if (images) await preview.screenshot({ path: `${images}/owner-document-tablet.png`, scale: 'css' });
    return;
  }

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
    await page.screenshot({ path: `${images}/operations-import-desktop.png`, scale: 'css' });
  }
  await page.getByRole('button', { name: '明細を取り込む', exact: true }).click();
  await expect(page.getByRole('status')).toContainText('を登録しました');
  await page.getByRole('searchbox').fill('高橋');
  const matched = page.getByRole('row').filter({ hasText: '高橋' });
  await expect(matched.getByText('入金済', { exact: true })).toBeVisible();
  await page.getByRole('button', { name: '督促', exact: true }).click();
  await page.getByRole('button', { name: '滞納者一覧' }).click();
  if (images && info.project.name === 'desktop') {
    await page.screenshot({ path: `${images}/operations-delinquency.png`, scale: 'css' });
  }
  await page.getByRole('searchbox').fill('佐藤');
  const late = page.getByRole('checkbox', { name: /佐藤.*の電話対応済み/ });
  await late.click();
  await expect(late).toBeChecked();
  await page.getByRole('button', { name: '予定・メモ', exact: true }).click();
  await page.getByLabel('次回対応予定日').fill(today);
  await page.getByLabel('担当者メモ').fill('架空の折返し予定を確認');
  await page.getByRole('button', { name: '保存', exact: true }).click();
  await expect(page.getByText('架空の折返し予定を確認', { exact: true })).toBeVisible();
  await page.getByText('対応履歴', { exact: true }).click();
  await expect(page.getByText(/対応済み · デモ経理担当.*架空の折返し予定を確認/)).toBeVisible();
  await page.getByRole('button', { name: '入金', exact: true }).click();
  await page.getByRole('button', { name: '照合要確認', exact: true }).click();
  const unresolved = page.getByRole('button', { name: 'カクウデモフメイの照合を確認' });
  await unresolved.click();
  await page.getByLabel('候補を検索').fill('高橋');
  await page.getByRole('button', { name: /高橋.*202号室/ }).click();
  await page.getByLabel('処理理由').fill('架空の振込証憑を確認');
  if (images && info.project.name === 'desktop') {
    await page.screenshot({ path: `${images}/operations-reconciliation.png`, scale: 'css' });
  }
  await page.getByRole('button', { name: '内容を確認' }).click();
  await page.getByRole('button', { name: '処理を保存' }).click();
  await expect(page.getByRole('status')).toContainText('照合結果を保存');
  await page.getByRole('button', { name: '取り込み履歴', exact: true }).click();
  if (images && info.project.name === 'desktop') {
    await page.screenshot({ path: `${images}/operations-import-history.png`, scale: 'css' });
  }
  await page.getByRole('button', { name: '送金', exact: true }).click();
  if (images && info.project.name === 'desktop') {
    await page.screenshot({ path: `${images}/operations-owner.png`, scale: 'css' });
  }
  await capture('05-remittance');
  page.once('dialog', dialog => dialog.accept());
  await page.getByRole('button', { name: '青山レジデンスを確認へ回す' }).click();
  await expect(page.getByRole('row').filter({ hasText: '青山レジデンス' }).getByText('確認待ち', { exact: true })).toBeVisible();
  await logout(page);
  await login(page, 'reviewer');
  await monthSelect.selectOption(month);
  await page.getByRole('button', { name: '送金', exact: true }).click();
  await page.getByLabel('明細の状態').selectOption('pending');
  page.once('dialog', dialog => dialog.accept());
  await page.getByRole('button', { name: '青山レジデンスを承認' }).click();
  await expect(page.getByRole('status')).toContainText('明細を更新');
  await page.getByLabel('明細の状態').selectOption('approved');
  page.once('dialog', dialog => dialog.accept());
  await page.getByRole('button', { name: '青山レジデンスを確定' }).click();
  for (const [name, extension] of [['確定済 PDF出力', 'pdf'], ['確定済 Excel出力', 'xlsx']]) {
    const file = await getDownload(page, () => page.getByRole('link', { name }).click());
    expect(file.suggestedFilename()).toBe(`owner-statements-${month}.${extension}`);
  }

  await page.getByRole('button', { name: 'オーナー向け明細書', exact: true }).click();
  await expect(page.getByRole('link', { name: '確定済 PDF出力' })).toHaveCount(0);
  await page.getByRole('button', { name: '青山不動産株式会社（A）の明細書を開く' }).click();
  await page.getByRole('button', { name: '明細書をプレビュー' }).click();
  const preview = page.getByRole('article', { name: 'オーナー向けプレビュー' });
  await expect(preview.getByRole('heading', { name: '賃料送金明細書' })).toBeVisible();
  await expect(preview.getByRole('heading', { name: '青山レジデンス' })).toBeVisible();
  await expect(preview.getByRole('heading', { name: '桜ハイツ' })).toHaveCount(0);
  const letter = await getDownload(page, () => preview.getByRole('link', { name: '個別PDF出力' }).click());
  await page.getByRole('checkbox', { name: '青山不動産株式会社（A）の明細書を選択' }).check();
  const archive = await getDownload(page, () => page.getByRole('link', { name: '選択分 Excel ZIP' }).click());
  expect(archive.suggestedFilename()).toBe(`rentflow-owners-${month}-xlsx.zip`);
  expect(letter.suggestedFilename()).toMatch(/^RF-\d{6}-[a-f0-9]+\.pdf$/);
  if (images) await preview.screenshot({ path: `${images}/owner-document-${info.project.name}.png`, scale: 'css' });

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
  const question = portal.locator('details').filter({ hasText: `架空の操作質問（${info.project.name}）` });
  await question.locator('summary').click();
  await expect(question.getByText(/どの画面で何をしようとしたか/)).toBeVisible();
  await expect(question.getByText(/対象月を選び、取引ID/)).toHaveCount(0);
  await question.getByLabel('返信（架空データのみ）').fill('CSVの列名の指定方法を教えてください');
  await question.getByRole('button', { name: '返信を送信' }).click();
  await expect(question.getByText(/対象月を選び、取引ID/)).toBeVisible();
  const tickets = await (await page.request.get('/api/support/tickets')).json();
  const created = tickets.find((entry: { description: string }) => entry.description === `架空の操作質問（${info.project.name}）`).messages[0].created;
  const local = new Date(created.replace(' ', 'T') + 'Z').toLocaleString('ja-JP', { timeZone: 'Asia/Tokyo' });
  await expect(question.getByLabel('会話履歴').getByRole('listitem').first().getByText(`お客様 · ${local} JST`, { exact: true })).toBeVisible();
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
    await page.screenshot({ path: `${images}/operations-ceo-desktop.png`, scale: 'css' });
  }
});

test('keeps the workspace, month and dirty forms through navigation', async ({ page }, info) => {
  await page.goto('/');
  await login(page, 'reviewer');
  const rental = page.getByRole('navigation', { name: '賃貸管理', exact: true });
  const sales = page.getByRole('navigation', { name: '売買・契約', exact: true });
  await expect(rental.getByRole('button')).toHaveText(['ホーム', '入金', '督促', '送金']);
  const month = page.getByLabel('対象月');
  await expect(month.locator('option')).toHaveCount(3);
  await month.selectOption({ index: 1 });
  const savedMonth = await month.inputValue();
  await page.getByRole('button', { name: '売買・契約', exact: true }).click();
  await expect(sales.getByRole('button')).toHaveText(['ホーム', '案件', '書類', '審査']);
  await expect(month).toHaveValue(savedMonth);
  await expect(page.getByRole('button', { name: '新規売買案件' })).toHaveCount(0);
  await page.getByRole('button', { name: 'ユーザーメニュー' }).click();
  await expect(page.getByRole('button', { name: '管理会社設定・データ交換' })).toHaveCount(0);
  await page.getByRole('button', { name: 'ユーザーメニュー' }).click();
  const schedule = page.getByRole('button', { name: /^契約・決済・引渡予定/ });
  const expectedCases = Number(await schedule.locator('strong').textContent());
  await schedule.click();
  await expect(page.getByRole('region', { name: '売買案件一覧' }).getByRole('button')).toHaveCount(expectedCases);
  await page.reload();
  await expect(page.getByRole('button', { name: '売買・契約', exact: true })).toHaveAttribute('aria-pressed', 'true');
  await expect(month).toHaveValue(savedMonth);
  await page.goBack();
  await expect(page.getByRole('heading', { name: '売買・契約ダッシュボード' })).toBeVisible();
  await page.goForward();
  await expect(page.getByRole('heading', { name: /契約・決済・引渡予定/ })).toBeVisible();
  await page.goto('/');
  await expect(page.getByRole('heading', { name: '売買・契約ダッシュボード' })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);

  if (info.project.name === 'tablet') {
    const viewport = page.viewportSize()!;
    await page.setViewportSize({ width: viewport.height, height: viewport.width });
    await expect(sales.getByRole('button')).toHaveCount(4);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  }
  if (info.project.name !== 'desktop') return;
  await logout(page);
  await login(page, 'accounting');
  await page.getByRole('button', { name: '売買・契約', exact: true }).click();
  await page.getByRole('button', { name: '新規売買案件' }).click();
  await page.getByLabel('案件名').fill('未保存の架空案件');
  page.once('dialog', dialog => dialog.dismiss());
  await page.evaluate(() => history.back());
  await expect(page.getByLabel('案件名')).toHaveValue('未保存の架空案件');
  await expect(page).toHaveURL(/filter=new/);
  page.once('dialog', dialog => dialog.accept());
  await page.evaluate(() => history.back());
  await expect(page.getByRole('heading', { name: '売買・契約ダッシュボード' })).toBeVisible();
});
