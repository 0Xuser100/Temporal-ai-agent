const fs = require("node:fs");
const { chromium } = require("playwright");

(async () => {
  const browser = await chromium.launch({ channel: "chrome", headless: true });
  try {
    const page = await browser.newPage({ viewport: { width: 1600, height: 1050 } });
    for (const label of ["success", "retry"]) {
      const id = fs.readFileSync("evidence/" + label + "-id.txt", "utf8").trim();
      await page.goto("http://localhost:16686/trace/" + id);
      await page.getByText("llm.chat", {exact: false}).first().waitFor({timeout: 45000});
      await page.screenshot({ path: "evidence/" + label + "-waterfall.png", fullPage: true });
    }
    await page.goto("http://localhost:3000/d/contract-review/contract-review-operations");
    await page.getByText("Oldest queued workflow task (seconds)", { exact: true }).first().waitFor();
    await page.screenshot({ path: "evidence/dashboard.png", fullPage: true });
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
