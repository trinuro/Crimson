import { defineConfig, devices } from '@playwright/test';

/**
 * Read environment variables from file.
 * https://github.com/motdotla/dotenv
 */
import dotenv from 'dotenv';
import path from 'path';
dotenv.config({ path: path.resolve(__dirname, '.env') }); // Only for localhost

/**
 * See https://playwright.dev/docs/test-configuration.
 */
export default defineConfig({
  testDir: './playwright_definitions',
  /* Run tests in files in parallel */
  fullyParallel: true,
  /* Fail the build on CI if you accidentally left test.only in the source code. */
  forbidOnly: !!process.env.CI,
  /* Retry on CI only */
  retries: process.env.CI ? 2 : 0,
  /* Opt out of parallel tests on CI. */
  workers: process.env.CI ? 1 : undefined,
  /* Reporter to use. See https://playwright.dev/docs/test-reporters */
  reporter: 'html',
  /* Shared settings for all the projects below. See https://playwright.dev/docs/api/class-testoptions. */
  use: {
    /* Base URL to use in actions like `await page.goto('')`. */
    // baseURL: 'http://localhost:3000',

    /* Collect trace when retrying the failed test. See https://playwright.dev/docs/trace-viewer */
    trace: 'on-first-retry',

    launchOptions: {
      env:{
        ...process.env,
        GDK_BACKEND: 'x11', // fix firefox cannot run in headed mode problem.
      }
    }
  },

  /* Configure projects for major browsers */
  projects: [
    {
      name: "login-test",
      testMatch: "login.test.ts",
      use: { ...devices['Desktop Chrome'] },
    },
    {
      name: "setup-authentication",
      testMatch: "auth.setup.ts",
      use: { ...devices['Desktop Chrome'] },
    },
    {
      name: 'chromium',
      testIgnore: ["auth.setup.ts", "login.test.ts"],
      dependencies: ['setup-authentication'],
      use: { 
        ...devices['Desktop Chrome'] , 
        storageState: 'playwright/.auth/user.json',
      },
    },

    {
      name: 'firefox',
      testIgnore: ["auth.setup.ts", "login.test.ts"],
      dependencies: ['setup-authentication'],
      use: { 
        ...devices['Desktop Firefox'] ,
        storageState: 'playwright/.auth/user.json',
      },
    },
  ],

  /* Run your local dev server before starting the tests */
  webServer: {
    command: 'docker compose up --build',
    url: 'http://localhost:5000',
    timeout: 300 * 1000, // 5 minutes instead of default 60s
    reuseExistingServer: !process.env.CI,
  },
});
