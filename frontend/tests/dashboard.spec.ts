import { expect, test } from '@playwright/test';

test('registers a monthly import, reviews audit history and exports statements', async ({ page }, testInfo) => {
  await page.goto('/');
  const mobile = testInfo.project.name === 'mobile';
  const operator = mobile ? 'demo-other' : 'demo-admin';
  await page.getByLabel('ユーザー名').fill(operator);
  await page.getByLabel('パスワード').fill((mobile ? process.env.RENTFLOW_E2E_OTHER_PASSWORD : process.env.RENTFLOW_E2E_PASSWORD)!);
  await page.getByRole('button', { name: 'ログイン' }).click();
  await expect(page.getByRole('heading', { name: '家賃管理ダッシュボード' })).toBeVisible();
  await expect(page.getByText(/300戸・オーナー30名/)).toBeVisible();
  const month = page.getByLabel('対象月');
  await expect(month).toHaveValue('2026-11');
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);

  const ledger = page.getByRole('region', { name: '入金一覧' });
  await expect(ledger.getByRole('row')).toHaveCount(21);
  await expect(ledger.getByRole('row').nth(1)).toBeInViewport();
  await page.getByLabel('入金状態', { exact: true }).selectOption('partial');
  await expect(ledger.getByText('一部入金', { exact: true }).first()).toBeVisible();
  await page.getByLabel('並び替え').selectOption('balance');
  await expect(ledger.getByRole('columnheader', { name: '残高' })).toHaveCSS('position', 'sticky');
  await page.getByLabel('入金状態', { exact: true }).selectOption('all');
  await page.getByRole('button', { name: 'メニューを折りたたむ' }).click();
  await page.getByRole('button', { name: 'メニューを展開' }).click();
  await page.getByRole('button', { name: '次へ' }).click();
  await expect(page.getByText('21–40 / 300件')).toBeVisible();
  await page.getByRole('searchbox').fill('存在しない架空物件');
  await expect(page.getByText('検索条件に一致する契約はありません。')).toBeVisible();

  const importer = page.getByRole('button', { name: '銀行明細を取り込む' });
  await importer.click();
  await expect(page.getByRole('dialog')).toContainText('対象月 2026-11');
  const file = page.getByLabel('CSV・Excelを選択');
  const customMapping = testInfo.project.name === 'desktop';
  if (customMapping) {
    await page.getByText('明細の列名を指定', { exact: true }).click();
    await page.getByLabel('列名を手動で指定する').check();
    await page.getByLabel('取引ID列').fill('受付番号');
    await page.getByText('明細の列名を指定', { exact: true }).click();
  }
  const fixture = {
    name: `synthetic-${testInfo.project.name}.csv`,
    mimeType: 'text/csv',
    buffer: Buffer.from(`${customMapping ? '受付番号' : 'id'},date,payer,amount\ntest-${testInfo.project.name},2026-11-28,架空名義-${testInfo.project.name},1234\n`),
  };
  await file.setInputFiles(fixture);
  await expect(page.getByRole('heading', { name: '取り込み前の確認' })).toBeVisible();
  await page.getByRole('button', { name: '明細を取り込む', exact: true }).click();
  await expect(page.getByRole('status')).toContainText('を登録しました。');
  await page.getByRole('button', { name: /^入金照合要確認/ }).click();
  await expect(page.getByText(`架空名義-${testInfo.project.name}`, { exact: true })).toBeVisible();

  await expect(importer).toHaveCount(0);
  await page.getByRole('button', { name: '入金管理', exact: true }).click();
  await importer.click();
  if (customMapping) {
    await page.getByText('明細の列名を指定', { exact: true }).click();
    await page.getByLabel('列名を手動で指定する').check();
    await page.getByLabel('取引ID列').fill('受付番号');
  }
  await file.setInputFiles(fixture);
  await expect(page.getByText('重複した取引IDを除いたファイルを選択してください。')).toBeVisible();
  await expect(page.getByRole('button', { name: '明細を取り込む', exact: true })).toBeDisabled();
  page.once('dialog', dialog => dialog.accept());
  await page.getByRole('button', { name: '閉じる', exact: true }).click();
  await page.getByRole('button', { name: /^入金照合要確認/ }).click();
  await expect(page.getByText(`架空名義-${testInfo.project.name}`, { exact: true })).toBeVisible();
  await page.getByRole('button', { name: '取り込み履歴' }).click();
  const auditRows = page.getByRole('row').filter({ hasText: fixture.name });
  await expect(auditRows).toHaveCount(1);
  await expect(auditRows.getByText('登録済', { exact: true })).toBeVisible();

  const screenshotPath = process.env.RENTFLOW_SCREENSHOTS;
  if (screenshotPath) {
    await page.evaluate(() => window.scrollTo(0, 0));
    await page.screenshot({ path: `${screenshotPath}/dashboard-${testInfo.project.name}.png`, scale: 'css' });
  }

  const reviewMonth = testInfo.project.name === 'mobile' ? '2026-09' : '2026-10';
  await month.selectOption(reviewMonth);
  await expect(page.getByText('この月の取り込み履歴はありません。')).toBeVisible();
  await expect(page.getByRole('progressbar', { name: '入金率' })).toHaveCount(0);
  await page.getByRole('button', { name: 'オーナー送金' }).click();
  await expect(page.getByRole('link', { name: /確定済 PDF出力/ })).toHaveCount(0);
  await page.getByLabel('青山レジデンスを選択').check();
  await page.getByLabel('桜ハイツを選択').check();
  page.once('dialog', dialog => {
    expect(dialog.message()).toMatch(/2件・送金予定額 ¥/);
    return dialog.accept();
  });
  await page.getByRole('button', { name: '一括確認申請' }).click();
  await expect(page.getByRole('status')).toContainText('2 件の明細を更新');
  await page.getByLabel('青山レジデンスを選択').check();
  await page.getByLabel('デモレジデンス 03を選択').check();
  await expect(page.getByText('同じ状態の明細を選択してください。')).toBeVisible();
  await expect(page.getByRole('button', { name: '一括承認', exact: true })).toHaveCount(0);
  await page.getByRole('button', { name: '入金管理', exact: true }).click();
  const pendingCard = page.getByRole('button', { name: /^承認待ち/ });
  await expect(pendingCard).toContainText('2');
  await pendingCard.click();
  await expect(page.getByLabel('明細の状態')).toHaveValue('pending');
  await expect(page.getByRole('region', { name: 'オーナー送金予定' }).getByRole('row')).toHaveCount(3);
  if (screenshotPath) {
    await page.getByRole('heading', { name: 'オーナー送金予定' }).evaluate(element => element.scrollIntoView({ block: 'start' }));
    await page.screenshot({ path: `${screenshotPath}/approvals-${testInfo.project.name}.png`, scale: 'css' });
  }
  await page.getByLabel('表示中の操作可能な明細をすべて選択').check();
  page.once('dialog', dialog => dialog.accept());
  await page.getByRole('button', { name: '一括承認', exact: true }).click();
  await expect(page.getByRole('status')).toContainText('2 件の明細を更新');
  await page.getByLabel('明細の状態').selectOption('approved');
  const first = page.getByRole('row').filter({ hasText: '青山レジデンス' });
  await expect(first.getByText('承認済み', { exact: true })).toBeVisible();
  await first.getByText('変更履歴').click();
  await expect(first.getByText(new RegExp(`確認待ち → 承認済み · ${operator}`))).toBeVisible();
  await page.getByLabel('表示中の操作可能な明細をすべて選択').check();
  page.once('dialog', dialog => dialog.accept());
  await page.getByRole('button', { name: '一括確定', exact: true }).click();
  await page.getByLabel('明細の状態').selectOption('all');
  for (const [label, extension] of [['確定済 PDF出力', 'pdf'], ['確定済 Excel出力', 'xlsx']]) {
    const download = page.waitForEvent('download');
    await page.getByRole('link', { name: label }).click();
    expect((await download).suggestedFilename()).toBe(`owner-statements-${reviewMonth}.${extension}`);
  }
  await page.getByRole('button', { name: '入金管理', exact: true }).click();
  await page.getByRole('button', { name: /^滞納者\s*\d/ }).click();
  await expect(page.getByLabel('電話対応', { exact: true })).toHaveValue('all');
  await page.getByRole('button', { name: '入金管理', exact: true }).click();
  await page.getByRole('button', { name: /^電話対応未完了/ }).click();
  await expect(page.getByLabel('電話対応', { exact: true })).toHaveValue('open');
  await page.getByLabel('電話対応', { exact: true }).selectOption('all');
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
  await page.getByRole('button', { name: '管理会社設定', exact: true }).click();
  await page.getByLabel('会社名', { exact: true }).fill(`架空管理会社 ${testInfo.project.name}`);
  await page.getByRole('button', { name: '会社設定を保存' }).click();
  await expect(page.getByText('会社設定を保存しました。')).toBeVisible();
  await expect(page.getByRole('button', { name: '変更内容' }).first()).toBeVisible();
  const images = process.env.RENTFLOW_DOC_SCREENSHOTS;
  if (images && !mobile) {
    await page.locator('.workspace-content').evaluate(element => element.scrollTo(0, 0));
    await page.screenshot({ path: `${images}/owner-document-settings.png`, scale: 'css' });
  }

});

test('reviews a paper entry and moves a support request through CS and CEO approval', async ({ page }, testInfo) => {
  const signIn = async (username: string, password: string) => {
    await page.getByLabel('ユーザー名').fill(username);
    await page.getByLabel('パスワード').fill(password);
    await page.getByRole('button', { name: 'ログイン' }).click();
  };
  await page.goto('/');
  await signIn('demo-admin', process.env.RENTFLOW_E2E_PASSWORD!);
  await page.getByText('紙の入金記録を入力', { exact: true }).click();
  await page.getByLabel('取引ID', { exact: true }).fill(`paper-${testInfo.project.name}`);
  page.once('dialog', dialog => dialog.dismiss());
  await page.getByRole('button', { name: '滞納者一覧', exact: true }).click();
  await expect(page.getByLabel('取引ID', { exact: true })).toHaveValue(`paper-${testInfo.project.name}`);
  page.once('dialog', dialog => dialog.accept());
  await page.getByRole('button', { name: '滞納者一覧', exact: true }).click();
  await expect(page.getByLabel('取引ID', { exact: true })).toHaveCount(0);
  await expect(page.getByRole('progressbar')).toHaveCount(0);
  await expect(page.getByRole('heading', { name: '滞納者一覧', exact: true })).toBeVisible();
  await page.getByRole('button', { name: '入金管理', exact: true }).click();
  await page.getByRole('button', { name: '紙の入金記録を入力' }).click();
  await page.getByLabel('取引ID', { exact: true }).fill(`paper-${testInfo.project.name}`);
  await page.getByLabel('入金額（円）').fill('250');
  await page.getByLabel('入居者候補').fill('サトウケンタ');
  await page.getByRole('button', { name: /佐藤/ }).click();
  await page.getByRole('button', { name: '入力内容を確認' }).click();
  await page.getByRole('button', { name: '修正する' }).click();
  await page.getByLabel('入金額（円）').fill('300');
  await page.getByRole('button', { name: '入力内容を確認' }).click();
  await expect(page.getByText(/¥300$/)).toBeVisible();
  await page.getByRole('button', { name: '入金を登録' }).click();
  await expect(page.getByText('手入力の入金を登録しました。')).toBeVisible();

  const description = `架空の要望 ${testInfo.project.name}`;
  await page.getByRole('button', { name: 'サポート', exact: true }).click();
  const portal = page.getByRole('region', { name: 'KAISOL サポート' });
  await portal.getByLabel('問い合わせ種別').selectOption('request');
  await portal.getByLabel('内容（架空データのみ）').fill(description);
  await portal.getByRole('button', { name: '問い合わせを送信' }).click();
  const opened = portal.locator('details').filter({ hasText: description });
  await expect(opened).toHaveCount(1);
  await expect(opened.locator('summary')).toContainText('受付済み');
  await page.getByRole('button', { name: 'サポートを閉じる' }).click();
  await page.getByRole('button', { name: 'ログアウト' }).click();

  await signIn('demo-cs', process.env.RENTFLOW_E2E_CS_PASSWORD!);
  await page.getByRole('button', { name: 'サポート', exact: true }).click();
  await portal.getByRole('button', { name: '管理画面' }).click();
  await opened.locator('summary').click();
  await opened.getByLabel('既存機能で解決').selectOption('development');
  await opened.getByLabel('改善提案').fill('架空の改善案');
  await opened.getByRole('button', { name: '分析を保存' }).click();
  await expect(opened.locator('summary')).toContainText('CEO承認待ち');
  await page.getByRole('button', { name: 'サポートを閉じる' }).click();
  await page.getByRole('button', { name: 'ログアウト' }).click();

  await signIn('demo-admin', process.env.RENTFLOW_E2E_PASSWORD!);
  await page.getByRole('button', { name: 'サポート', exact: true }).click();
  await portal.getByRole('button', { name: '管理画面' }).click();
  await expect(portal.getByRole('heading', { name: 'CEO 承認ダッシュボード' })).toBeVisible();
  await opened.locator('summary').click();
  await opened.getByRole('button', { name: '承認', exact: true }).click();
  await expect(opened.locator('summary')).toContainText('開発承認済み');
  await expect(portal.getByText(/GitHub連携、自動開発は未接続/)).toBeVisible();
});
