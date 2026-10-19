import { test, expect } from '@playwright/test';

test('Login', async ({ page }) => {
  await page.goto('http://localhost:5000/login');
  await page.getByRole('textbox', { name: 'Username' }).fill('crimson');
  await page.getByRole('textbox', { name: 'Password' }).fill('crimson');
  await page.getByRole('button', { name: 'Login' }).click();
  
  await expect(page).toHaveTitle("Dashboard - User Management");
});
