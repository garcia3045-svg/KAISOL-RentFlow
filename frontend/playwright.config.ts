import { defineConfig, devices } from '@playwright/test';

export default defineConfig({
  testDir: './tests',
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
