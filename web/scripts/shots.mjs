// Headless screenshots of the mock build, for review.
// Runs on jeranaias from a scratch dir with playwright installed:
//   node shots.mjs http://127.0.0.1:5180 out/
import { chromium } from "playwright";

const base = process.argv[2] ?? "http://127.0.0.1:5180";
const out = process.argv[3] ?? "shots";
const draft = "d-20417b";

const browser = await chromium.launch({ args: ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"] });
const errors = [];
const timings = [];

async function session(scheme, fn) {
  const ctx = await browser.newContext({ viewport: { width: 1600, height: 900 }, colorScheme: scheme });
  const page = await ctx.newPage();
  page.on("pageerror", (e) => errors.push(`${scheme} pageerror: ${e.message}`));
  page.on("console", (m) => { if (m.type() === "error") errors.push(`${scheme} console: ${m.text()}`); });
  await fn(page);
  await ctx.close();
}

const mk = (page, prefix) => ({
  shot: async (name, wait = 350) => { await page.waitForTimeout(wait); await page.screenshot({ path: `${out}/${prefix}${name}.png` }); console.log("shot", prefix + name); },
  key: async (k) => { await page.keyboard.press(k); await page.waitForTimeout(200); },
});

await session("light", async (page) => {
  const { shot, key } = mk(page, "");
  await page.goto(`${base}/#/`);
  await page.waitForSelector("table.grid tbody tr td a");
  await shot("01-parts");
  await page.click("text=Upload STEP…");
  await page.fill(".form label input >> nth=0", "BRK-30112");
  await shot("02-upload");
  await key("Escape");

  await page.goto(`${base}/#/drafts/${draft}`);
  await shot("03-loading-skeleton", 60);
  await page.waitForSelector(".viewcube");
  await shot("04-review-routing", 900);
  // hover a row: faces light up
  await page.hover('tr[data-key="op:20"]');
  await shot("05-hover-op20", 300);
  await page.mouse.move(5, 5);
  // interaction timing: j selects and expands a flagged row
  let t0 = Date.now(); await key("j"); timings.push(["j->select", Date.now() - t0 - 200]);
  await shot("06-routing-flagged-selected", 600);
  await key("j");
  await shot("07-inspection-flagged-selected", 600);
  await key("Enter");
  await shot("08-inspection-editing");
  await key("Escape");
  await key("3");
  await page.waitForSelector(".drawing .sheet svg");
  await page.click('[data-balloon="5"]');
  await shot("09-drawing", 500);
  await page.hover('[data-balloon="7"]');
  await shot("10-drawing-hover", 300);
  await key("4");
  await shot("11-questions");
  await key("5");
  await shot("12-history", 500);
  await key("?");
  await shot("13-shortcuts");
  await key("Escape");
  await key("1");
  // setup view
  await key("s");
  await shot("14-setup-1", 900);
  await key("ArrowRight"); await key("ArrowRight");
  await shot("15-setup-3", 900);
  await key("Escape");
  await page.waitForTimeout(500);
  // section + measure
  await page.click("text=Section");
  await shot("16-section", 500);
  await page.click("text=Section");
  await page.click("text=Measure");
  const box = await page.locator(".viewer canvas").boundingBox();
  await page.mouse.click(box.x + box.width * 0.42, box.y + box.height * 0.45);
  await page.mouse.click(box.x + box.width * 0.62, box.y + box.height * 0.55);
  await shot("17-measure", 400);
  await page.click("text=Measure");
  await page.hover(".tip");
  await shot("18-approve-tooltip");
  // answer, accept flagged, approve, release
  await key("4");
  await page.fill(".q input", "40");
  await page.click(".q button.primary");
  await page.waitForTimeout(600);
  await page.click("text=Accept flagged…");
  await shot("19-accept-flagged-dialog");
  await page.check(".dialog input[type=checkbox]");
  await page.click(".dialog footer button.primary");
  await shot("20-approved", 700);
  await page.click("text=Release…");
  await shot("21-release-confirm");
  await page.click(".dialog footer button.primary");
  await shot("22-release-progress", 1500);
  await page.waitForTimeout(3200);
  await shot("23-released");
});

await session("dark", async (page) => {
  const { shot, key } = mk(page, "dark-");
  await page.goto(`${base}/#/`);
  await page.waitForSelector("table.grid tbody tr td a");
  await shot("01-parts");
  await page.goto(`${base}/#/drafts/${draft}`);
  await page.waitForSelector(".viewcube");
  await page.waitForTimeout(900);
  await key("j");
  await shot("02-routing", 600);
  await key("3");
  await page.waitForSelector(".drawing .sheet svg");
  await shot("03-drawing", 500);
  await key("2");
  await shot("04-inspection");
});

console.log("TIMINGS", JSON.stringify(timings));
console.log("ERRORS", JSON.stringify(errors));
await browser.close();
