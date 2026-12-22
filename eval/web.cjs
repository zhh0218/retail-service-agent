// The test uses a new headless browser with no user profile or external network.
const { chromium } = require("playwright-core");
const assert = require("node:assert/strict");
const [base, profile] = process.argv.slice(2);
(async () => {
  const browser = await chromium.launch({
    headless: true,
    executablePath: process.env.BROWSER_EXE || undefined,
  });
  const errors = [];
  try {
    for (const width of [1366, 390]) {
      const context = await browser.newContext({ viewport: { width, height: width > 600 ? 820 : 844 } });
      await context.route("**/*", (route) =>
        route
          .request()
          .url()
          .startsWith(base + "/")
          ? route.continue()
          : route.abort(),
      );
      const p = await context.newPage();
      p.on("pageerror", (error) => errors.push(String(error)));
      p.setDefaultTimeout(9000);
      const click = (key) =>
        p
          .locator('[data-action="' + key + '"]:visible')
          .first()
          .click();
      const shot = async (key) => {
        assert(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
        await p.screenshot({
          path: "var/web/" + profile + "-" + width + "-" + key + ".png",
          fullPage: true,
        });
      };
      const send = async (text) => {
        await p.locator("textarea").fill(text);
        await p.locator("#send button").click();
      };
      await p.goto(base);
      await p.locator("#verify").waitFor();
      await shot("start");
      await p.locator("#verify button").click();
      await p.locator("#workbench").waitFor();
      if (profile === "local") {
        await p.selectOption("#strategy", "agent");
        await send("咖啡机找8 bar，没有就看9、7，用礼品卡");
        await p.locator("#checkpoint").waitFor();
        await click("oneStep");
        await p.getByText(/1 步 ·/).waitFor();
        await click("pausePlan");
        await p.getByText(/步 · 已暂停/).waitFor();
        await p.reload();
        await p.locator('[data-action="resumePlan"]').waitFor();
        assert.equal(await p.inputValue("#strategy"), "agent");
        await click("resumePlan");
        await click("continuous");
        await p.getByText(/步 · 等您确认/).waitFor();
        await shot("plan");
        await click("planInfo");
        await p
          .locator("#content")
          .getByText(/第 1 次决策/)
          .waitFor();
        await click("close");
        await p.selectOption("#strategy", "fixed");
      }
      await click("edit");
      await p.locator('[name="pressures"]').fill("9");
      await p.selectOption('[name="cpu"]', "7");
      await p.selectOption('[name="payment"]', "gift_card");
      await p.locator("#edit .primary").click();
      await p
        .locator(".total")
        .getByText(/42\.55/)
        .or(p.locator(".total").filter({ hasText: "42.55" }))
        .first()
        .waitFor();
      await send("咖啡机水箱至少2升，换信用卡");
      await p.locator("#checkout [data-action=withdraw]").waitFor();
      await p.reload();
      await click("evidence");
      await p.locator(".field").first().waitFor();
      await shot("evidence");
      await click("close");
      await click("withdraw");
      await click("withdrawNow");
      await click("again");
      await p.locator("#checkout [data-action=confirm]:enabled").waitFor();
      await click("removeLaptop");
      await p.locator(".total").filter({ hasText: "42.05" }).waitFor();
      await shot("review");
      await click("confirm");
      await click("submit");
      await p.getByText("换货申请回执", { exact: true }).waitFor();
      await click("close");
      await click("replay");
      await p.getByText(/已返回原回执/).waitFor();
      assert.equal(await p.locator("#status b").innerText(), "1");
      await click("reset");
      await click("doReset");
      await p.locator("#suggestions [data-action=both]").waitFor();
      await click("switch");
      await p.selectOption("#scope", "shared");
      await p.locator("#verify button").click();
      await p.getByText("共享订单", { exact: true }).waitFor();
      await click("sync");
      assert(await p.locator("#reset").isHidden());
      await context.close();
      console.log("PASS", profile, width);
    }
    assert.deepEqual(errors, []);
  } finally {
    await browser.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
