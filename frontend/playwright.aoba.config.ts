import { randomBytes } from 'node:crypto';
import { defineConfig } from '@playwright/test';
import base from './playwright.config';

const password = process.env.RENTFLOW_AOBA_TEST_PASSWORD ??= randomBytes(24).toString('base64url');
const mode = process.env.RENTFLOW_AOBA_TEST_MODE === 'loaded' ? 'loaded' : 'empty';
const servers = Array.isArray(base.webServer) ? base.webServer : [];
export default defineConfig({
  ...base,
  testIgnore: [],
  testMatch: '**/aoba.spec.ts',
  projects: base.projects?.filter(project => project.name === 'desktop'),
  webServer: servers.map((server, index) => index === 0 ? {
    ...server,
    env: {
      ...server.env,
      RENTFLOW_REALISTIC_DEMO: mode,
      RENTFLOW_SALES_DATE: '2026-11-30',
      RENTFLOW_DEMO_PASSWORDS: JSON.stringify({ 'demo-admin': password }),
    },
  } : server),
});
