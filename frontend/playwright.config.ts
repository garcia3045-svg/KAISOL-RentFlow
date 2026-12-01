import { randomBytes } from 'node:crypto';
import { defineConfig, devices } from '@playwright/test';

// Ephemeral credentials for the isolated browser-test database.
process.env.RENTFLOW_E2E_PASSWORD ??= randomBytes(24).toString('base64url');
process.env.RENTFLOW_E2E_OTHER_PASSWORD ??= randomBytes(24).toString('base64url');
process.env.RENTFLOW_E2E_CS_PASSWORD ??= randomBytes(24).toString('base64url');

export default defineConfig({
  testDir: './tests',
  testIgnore: ['**/sales.spec.ts', '**/aoba.spec.ts'],
  use: {
    baseURL: 'http://127.0.0.1:5174',
    launchOptions: { executablePath: process.env.RENTFLOW_CHROMIUM },
  },
  projects: [
    { name: 'desktop', use: { ...devices['Desktop Chrome'] } },
    { name: 'mobile', use: { ...devices['Pixel 7'] } },
  ],
  webServer: [
    {
      command: 'bash ../frontend/tests/start-api.sh',
      cwd: '../backend',
      env: {
        RENTFLOW_DEMO_PASSWORDS: JSON.stringify({
          'demo-admin': process.env.RENTFLOW_E2E_PASSWORD,
          'demo-other': process.env.RENTFLOW_E2E_OTHER_PASSWORD,
          'demo-cs': process.env.RENTFLOW_E2E_CS_PASSWORD,
        }),
        RENTFLOW_INSECURE_LOCAL: '1',
      },
      gracefulShutdown: { signal: 'SIGTERM', timeout: 5000 },
      url: 'http://127.0.0.1:8001/api/health',
      reuseExistingServer: false,
    },
    {
      command: 'npm run dev -- --host 127.0.0.1 --port 5174 --strictPort',
      url: 'http://127.0.0.1:5174',
      env: { RENTFLOW_API_ORIGIN: 'http://127.0.0.1:8001' },
      reuseExistingServer: false,
    },
  ],
});
