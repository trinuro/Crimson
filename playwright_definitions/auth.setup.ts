import { test as setup, expect } from '@playwright/test';

const authFile = 'playwright/.auth/user.json';

setup('authenticate', async ({ page }) => {
  await page.goto('http://localhost:5000/login');
  await page.getByRole('textbox', { name: 'Username' }).fill('crimson');
  await page.getByRole('textbox', { name: 'Password' }).fill('crimson');
  await page.getByRole('button', { name: 'Login' }).click();

  // Wait for dashboard to appear
  await expect(page).toHaveTitle("Dashboard - User Management");

  // Save authentication cookies & localStorage
  await page.context().storageState({ path: authFile });
});