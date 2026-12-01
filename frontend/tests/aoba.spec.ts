import { expect, test } from '@playwright/test';
import { resolve } from 'node:path';

const input = (file: string) => resolve('../demo/aoba/rental', file);
const loaded = process.env.RENTFLOW_AOBA_TEST_MODE === 'loaded';

test('Aoba sales workspace starts in the selected mode and measures the actual workflow', async ({ page }) => {
  await page.goto('/');
  await page.getByLabel('ユーザー名').fill('demo-admin');
  await page.getByLabel('パスワード').fill(process.env.RENTFLOW_AOBA_TEST_PASSWORD!);
  await page.getByRole('button', { name: 'ログイン' }).click();
  await expect(page.getByText('株式会社青葉不動産 · 架空営業デモ')).toBeVisible();
  const menu = page.getByRole('button', { name: 'ユーザーメニュー' });
  const reportLink = page.getByRole('button', { name: '青葉デモ · 計測とレポート' });
  await menu.click();
  await reportLink.click();
  await expect(page.getByRole('heading', { name: '青葉デモの業務レポート' })).toBeVisible();
  await expect(page.getByText('未計測', { exact: true }).first()).toBeVisible();
  await page.getByRole('button', { name: '計測を開始' }).click();
  if (!loaded) {
    await menu.click();
    await page.getByRole('button', { name: '管理会社設定・データ交換' }).click();
    await page.getByText('マスター取り込み・標準ファイル', { exact: true }).click();
    for (const [type, count] of [['owners', 30], ['properties', 25], ['units', 300]] as const) {
      await page.getByLabel('種類', { exact: true }).selectOption(type);
      await page.getByLabel('マスターCSV・Excel').setInputFiles(input(type + '.xlsx'));
      await page.getByRole('button', { name: 'マスタープレビュー', exact: true }).click();
      await expect(page.getByText(`${count}件 · 先頭20件を表示`)).toBeVisible();
      page.once('dialog', dialog => dialog.accept());
      await page.getByRole('button', { name: 'マスターを登録' }).click();
      await expect(page.getByText(`${count}件を登録しました。`)).toBeVisible();
    }
    await page.getByRole('button', { name: '入金', exact: true }).click();
    await page.getByRole('button', { name: '銀行明細を取り込む' }).click();
    await page.getByLabel('CSV・Excelを選択').setInputFiles(input('bank-2026-11.csv'));
    await expect(page.getByRole('heading', { name: '取り込み前の確認' })).toBeVisible();
    await page.getByRole('button', { name: '明細を取り込む', exact: true }).click();
    await expect(page.getByText(/bank-2026-11.csv を登録しました/)).toBeVisible();
  } else {
    await page.getByRole('button', { name: '売買・契約', exact: true }).click();
    await page.getByRole('region', { name: '売買案件一覧' }).getByRole('button', { name: /外部修正版/ }).click();
    await page.getByRole('button', { name: '契約書類を開く' }).click();
    await expect(page.getByRole('textbox', { name: '書類本文' })).toHaveValue(/残代金：31200000/);
    await page.getByRole('button', { name: '差分比較', exact: true }).click();
    await page.getByLabel('修正前').selectOption({ label: '版 1' });
    await page.getByLabel('修正後').selectOption({ label: '版 2' });
    await page.getByRole('button', { name: '差分を比較' }).click();
    await expect(page.locator('.diff-replace').filter({ hasText: '31350000' })).toBeVisible();
  }
  await menu.click();
  await reportLink.click();
  await page.getByRole('button', { name: '計測を停止' }).click();
  await page.getByLabel('同じ作業範囲の従来時間（分・任意）').fill('15');
  await expect(page.getByText(/計測済み操作.*削減.*%/)).toBeVisible();
  await expect(page.getByText('296件', { exact: true })).toBeVisible();
  await expect(page.getByText('291件', { exact: true })).toBeVisible();
  await expect(page.getByText('5件', { exact: true })).toBeVisible();
});
