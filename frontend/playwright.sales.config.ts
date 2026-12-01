import { randomBytes } from 'node:crypto';
import { defineConfig, devices } from '@playwright/test';
import base from './playwright.config';

const passwords = Object.fromEntries(['admin', 'accounting', 'reviewer', 'cs'].map(role => {
  const name = `RENTFLOW_SALES_TEST_${role.toUpperCase()}`;
  process.env[name] ??= randomBytes(24).toString('base64url');
  return [`demo-${role}`, process.env[name]];
}));
const today = new Date(Date.now() + 9 * 3600 * 1000).toISOString().slice(0, 10);
const servers = Array.isArray(base.webServer) ? base.webServer : [];
export default defineConfig({
  ...base,
  // All three viewport projects use the same writable demo database.
  workers: 1,
  reporter: process.env.CI ? [['list'], ['github']] : 'list',
  testIgnore: [],
  testMatch: '**/sales.spec.ts',
  projects: [...(base.projects ?? []), { name: 'tablet', use: { ...devices['iPad (gen 7)'], browserName: 'chromium' } }],
  webServer: servers.map((server, index) => index === 0 ? {
    ...server,
    env: {
      ...server.env,
      RENTFLOW_SALES_DATE: today,
      RENTFLOW_DEMO_PASSWORDS: JSON.stringify(passwords),
    },
  } : server),
});
