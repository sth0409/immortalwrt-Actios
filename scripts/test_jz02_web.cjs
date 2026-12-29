// Run with Node and playwright-core. Serve local files and intercept every request.
const assert = require("node:assert/strict");
const path = require("node:path");
const { chromium } = require("playwright-core");

async function exercise(browser, width) {
  const page = await browser.newPage({ viewport: { width, height: 900 } });
  page.setDefaultTimeout(4000);
  const posted = [], errors = [];
  let rejection = "";
  page.on("pageerror", e => errors.push(e.message));
  await page.route("**/*", route => {
    const req = route.request();
    const url = new URL(req.url());
    if (url.hostname === "test.invalid" && ["/index.html", "/style.css", "/app.js"].includes(url.pathname)) {
      return route.fulfill({ path: path.join(__dirname, "../docs", url.pathname) });
    }
    const headers = { "Access-Control-Allow-Origin": "*", "Access-Control-Allow-Headers": "Authorization, Content-Type" };
    if (req.method() === "OPTIONS") return route.fulfill({ headers, status: 204 });
    if (url.origin !== "https://api.github.com") return route.abort();
    switch (url.pathname) {
      case "/repos/local/demo":
        return route.fulfill({ headers, json: { full_name: "local/demo", default_branch: "test-jz02" } });
      case "/repos/local/demo/actions/workflows":
        return route.fulfill({ headers, json: { workflows: [{ id: 6, path: ".github/workflows/Build_高通410 imm-old.yml" },
          { id: 7, path: ".github/workflows/Build_高通410 imm.yml" }] } });
      case "/repos/local/demo/actions/workflows/7/dispatches":
        posted.push(req.postDataJSON());
        return route.fulfill(rejection
          ? { headers, status: 422, json: { message: rejection } }
          : { headers, status: 204 });
      default:
        return route.abort();
    }
  });
  await page.clock.install();
  await page.goto("https://test.invalid/index.html");
  const options = page.locator("#jz02-options");
  const summary = page.locator("#build-summary");
  const router = page.locator("#bypass-router");
  const runtime = page.locator("#maoxiong-runtime");
  const build = page.locator("#btn-build");
  const status = page.locator("#build-status");
  assert.ok(await options.isHidden());
  await page.fill("#repo", "local/demo");
  await page.fill("#token", "mock-only");
  await page.click("#btn-verify");
  await page.waitForSelector("#auth-status.success");
  await page.click('[data-id="jz02v10"]');
  await page.click('[data-pkg="luci-app-ttyd"]');
  await page.fill("#custom-packages", "htop，curl");
  await page.fill("#sys-ip", "192.0.2.1");
  await page.fill("#sys-hostname", "testbox");
  await page.fill("#sys-hash", "abcdefa");
  assert.ok(await options.isVisible());
  assert.ok(!(await router.isChecked()) && !(await runtime.isChecked()));
  const base = { upstream: "lkiuyu/immortalwrt", ssh: "false", custom_hash: "abcdefa",
    extra_packages: "luci-app-ttyd,htop,curl,__ip__192.0.2.1,__hostname__testbox" };

  for (const [r, m] of [[false, false], [true, false], [false, true], [true, true]]) {
    await router.setChecked(r);
    await runtime.setChecked(m);
    const text = await summary.innerText();
    assert.ok(text.includes("test-jz02") && text.includes("IPK"));
    assert.equal(text.includes("TProxy"), m && !r);
    assert.equal(text.includes("fw4"), r);
    assert.equal(text.includes("Python"), m);
    assert.equal((text.match(/开启/g) || []).length, Number(r) + Number(m));
    rejection = "Unexpected inputs provided: bypass_router, maoxiong_runtime";
    const before = posted.length;
    await build.click();
    await page.waitForSelector("#build-status.error");
    assert.match(await status.innerText(), /不支持/);
    assert.equal(posted.length, before + 1);
    assert.deepEqual(posted.at(-1), { ref: "test-jz02", inputs: { ...base, profile: "jz02v10",
      bypass_router: String(r), maoxiong_runtime: String(m) } });
  }

  for (const lang of ["zh", "en"]) {
    if (lang === "en") await page.click("#btn-lang");
    assert.ok(await runtime.isChecked() && await router.isChecked());
    assert.match(await options.innerText(), lang === "zh" ? /旁路由增强/ : /Bypass router support/);
    assert.match(await status.innerText(), lang === "zh" ? /不支持/ : /does not support/);
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
    const runtimeValue = summary.locator(".row .value").last();
    assert.ok((await runtimeValue.boundingBox()).width >= 120);
    const cards = await options.locator("label").evaluateAll(labels => labels.map(l => l.offsetTop));
    assert.equal(cards[0] === cards[1], width > 560);
    if (process.env.SCREEN_DIR) {
      await page.locator("#section-build").screenshot({ path: path.join(process.env.SCREEN_DIR, width + lang + "summary.png") });
      await page.locator("#section-sysconfig").screenshot({ path: path.join(process.env.SCREEN_DIR, width + lang + ".png") });
    }
  }
  await page.click("#btn-theme");
  assert.equal(await page.locator("html").getAttribute("data-theme"), "dark");
  assert.ok(await router.isChecked() && await runtime.isChecked());
  rejection = "Validation Failed";
  await build.click();
  await page.waitForFunction(() => document.getElementById("build-status").innerText.includes("No other branch"));
  assert.equal(posted.length, 5);
  rejection = "";
  await build.click();
  await page.waitForSelector("#build-status.success");
  assert.equal(posted.length, 6);
  assert.deepEqual(posted.at(-1), { ref: "test-jz02", inputs: {
    ...base, profile: "jz02v10", bypass_router: "true", maoxiong_runtime: "true"
  } });
  assert.ok(await build.isDisabled());
  await page.clock.fastForward(3100);
  await page.click('[data-id="ufi003"]');
  assert.ok(await options.isHidden());
  assert.doesNotMatch(await summary.innerText(), /IPK|Maoxiong/);
  await page.click('[data-id="jz02v10"]');
  assert.ok(!(await router.isChecked()) && !(await runtime.isChecked()));
  await page.click('[data-id="ufi003"]');
  await build.click();
  await page.waitForSelector("#build-status.success");
  assert.equal(posted.length, 7);
  assert.deepEqual(posted.at(-1), { ref: "test-jz02", inputs: { ...base, profile: "ufi003" } });
  await page.fill("#repo", "local/changed");
  assert.ok(await build.isDisabled());
  assert.doesNotMatch(await summary.innerText(), /test-jz02/);
  assert.deepEqual(errors, []);
  console.log(width, "px · 4 combinations, bilingual layout, 422 handling, device switch and legacy dispatch OK");
  await page.close();
}

(async () => {
  const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH });
  try {
    for (const width of [1280, 390, 320]) await exercise(browser, width);
  } finally {
    await browser.close();
  }
})().catch(e => { console.error(e); process.exitCode = 1; });
