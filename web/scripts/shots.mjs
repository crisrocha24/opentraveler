// Headless screenshots of the mock build, for review.
// Runs on jeranaias from a scratch dir with playwright installed:
//   node shots.mjs http://127.0.0.1:5180 out/
import { chromium } from "playwright";

const base = process.argv[2] ?? "http://127.0.0.1:5180";
const out = process.argv[3] ?? "shots";
const draft = "d-20417b";

const browser = await chromium.launch({ args: ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"] });
const page = await browser.newPage({ viewport: { width: 1600, height: 900 }, deviceScaleFactor: 1 });
const errors = [];
page.on("pageerror", (e) => errors.push(`pageerror: ${e.message}`));
page.on("console", (m) => { if (m.type() === "error") errors.push(`console: ${m.text()}`); });

const shot = async (name) => { await page.waitForTimeout(400); await page.screenshot({ path: `${out}/${name}.png` }); console.log("shot", name); };
const key = async (k) => { await page.keyboard.press(k); await page.waitForTimeout(250); };

await page.goto(`${base}/#/`);
await page.waitForSelector("table.grid tbody tr td a");
await shot("01-parts");

await page.click("text=Upload STEP…");
await page.fill(".form label input >> nth=0", "BRK-30112");
await shot("02-upload");
await key("Escape");

await page.goto(`${base}/#/drafts/${draft}`);
await page.waitForSelector(".viewer canvas");
await page.waitForTimeout(1200);
await shot("03-review-routing");
await key("j");
await shot("04-routing-flagged-selected");
await key("j");
await shot("05-inspection-flagged-selected");
await key("Enter");
await shot("06-inspection-editing");
await key("Escape");
await key("3");
await page.waitForSelector(".drawing .sheet svg");
await page.waitForTimeout(500);
await page.click('[data-balloon="5"]');
await shot("07-drawing");
await key("4");
await shot("08-questions");
await key("5");
await page.waitForTimeout(300);
await shot("09-history");
await key("?");
await shot("10-shortcuts");
await key("Escape");
await page.hover(".tip");
await shot("11-approve-tooltip");

// answer the question, then accept flagged and approve
await key("4");
await page.fill(".q input", "40");
await page.click(".q button.primary");
await page.waitForTimeout(600);
await page.click("text=Accept flagged…");
await shot("12-accept-flagged-dialog");
await page.check(".dialog input[type=checkbox]");
await page.click(".dialog footer button.primary");
await page.waitForTimeout(600);
await shot("13-approved");
await page.click("text=Release…");
await page.click(".dialog footer button.primary");
await page.waitForTimeout(1800);
await shot("14-release-progress");
await page.waitForTimeout(4500);
await shot("15-released");

console.log("ERRORS", JSON.stringify(errors));
await browser.close();
