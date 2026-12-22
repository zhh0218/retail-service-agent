// Exercise the exact files that Pages will host, also usable with file:// offline.
const assert = require("node:assert/strict");
const { pathToFileURL } = require("node:url");
const { resolve } = require("node:path");
const { chromium } = require("playwright-core");
(async () => {
  const browser = await chromium.launch({
    headless: true,
    executablePath: process.env.BROWSER_EXE || undefined,
  });
  try {
    for (const width of [1366, 390]) {
      const page = await browser.newPage({ viewport: { width, height: 844 } });
      const errors = [];
      page.on("pageerror", (err) => errors.push(err.message));
      await page.route("**/*", (r) =>
        r.request().url().startsWith("file:") ? r.continue() : r.abort(),
      );
      await page.goto(pathToFileURL(resolve("showcase/index.html")).href);
      page.setDefaultTimeout(4000);
      assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
      const next = page.locator("#next");
      for (let i = 0; i < 5; i++) await next.click();
      assert(await next.isDisabled());
      assert.match(await page.locator("#observation").innerText(), /42\.05/);
      for (const key of ["failure", "pause"]) {
        await page.locator('[data-case="' + key + '"]').click();
        assert.match(await page.locator("#observation").innerText(), /没有生成/);
      }
      await page.locator("#text").fill("想改卡，还要换成不锈钢");
      await page.locator("#ask button").click();
      assert(await page.locator("#confirm").isDisabled());
      await page.locator("#reset").click();
      await page.locator("#presets button").first().click();
      assert.match(await page.locator("#total").innerText(), /42\.05/);
      await page.locator("#confirm").click();
      await page.locator("#confirm").click();
      assert.match(await page.locator("#writes").innerText(), /1 次/);
      assert.deepEqual(errors, []);
      await page.close();
      console.log("PASS static replay + sandbox", width);
    }
  } finally {
    await browser.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
