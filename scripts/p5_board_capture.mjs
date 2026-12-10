// P5' board capture (proposal r4 §5): one page load per board, as a visitor would,
// saving the board's own JSON answers for scripts/p5_compare.py's readers.
//
// Usage: node scripts/p5_board_capture.mjs BOARD OUT [BACK_TO_UTC]
//   BOARD: sfo | dfw | changi
//   OUT: a new folder; gets captured_utc.txt, index.txt and the saved answers
//   BACK_TO_UTC (changi only): click "Show earlier flights" until every
//     direction's earliest scheduled time is at or before this (max 40 clicks)
//
// SFO and DFW boards show roughly the last four hours and the rest of the day,
// so a recorded hour needs several captures (see the readers in p5_compare.py).
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const { chromium } = await import(path.join(here, "../frontend/node_modules/playwright/index.mjs"));

const UA = "Mozilla/5.0 (ClearFlight-API dev validation; non-commercial; github.com/Yoyo-su/ClearFlight-API)";
const ZONES = { sfo: "America/Los_Angeles", dfw: "America/Chicago", changi: "Asia/Singapore" };
const PAGES = {
  sfo: [["https://www.flysfo.com/flight-info/flight-status", /\/flysfo\/api\/flight-status$/]],
  dfw: [["https://www.dfwairport.com/flights/", /api\.dfwairport\.mobi\/flights\?/]],
  changi: [
    ["https://www.changiairport.com/en/flights/departures.html", /ca-appsync\.lz\.changiairport\.com\/graphql/],
    ["https://www.changiairport.com/en/flights/arrivals.html", /ca-appsync\.lz\.changiairport\.com\/graphql/],
  ],
};

const [, , board, out, backTo] = process.argv;
if (!PAGES[board] || !out || (backTo && (board !== "changi" || !/^\d{4}-\d\d-\d\dT\d\d:\d\d(:\d\d)?Z$/.test(backTo)))) {
  console.error("usage: p5_board_capture.mjs sfo|dfw|changi OUT [BACK_TO_UTC]");
  process.exit(64);
}
fs.mkdirSync(out, { recursive: false });
fs.writeFileSync(path.join(out, "captured_utc.txt"), new Date().toISOString() + "\n");

const index = [];
const problems = [];
const requests = [];
let n = 0;
const browser = await chromium.launch();
try {
  for (const [url, wanted] of PAGES[board]) {
    const page = await browser.newPage({ userAgent: UA, timezoneId: ZONES[board] });
    const earliest = [];
    const pending = [];
    page.on("response", (r) => {
      if (!wanted.test(r.url())) return;
      pending.push(save(r));
    });
    page.on("request", (q) => {
      if (wanted.test(q.url())) requests.push(JSON.stringify({ url: q.url(), body: q.postData() }));
    });
    const save = async (r) => {
      try {
        const body = await r.text();
        if (!r.ok()) throw new Error(`HTTP ${r.status()}`);
        JSON.parse(body);
        const name = `r${n++}.json`;
        fs.writeFileSync(path.join(out, name), body);
        fs.writeFileSync(path.join(out, `${name}.request`), r.request().postData() ?? "");
        index.push(`${name} ${body.length} ${r.status()} ${r.url().slice(0, 160)}`);
        if (board === "changi") {
          for (const f of JSON.parse(body)?.data?.getFlights?.flights ?? []) {
            earliest.push(`${f.scheduled_date}T${f.scheduled_time}:00+08:00`);
          }
        }
      } catch (e) {
        index.push(`error ${String(e).slice(0, 120)} ${url}`);
        problems.push(`answer not saved: ${String(e).slice(0, 80)}`);
      }
    };
    try {
      await page.goto(url, { waitUntil: "networkidle", timeout: 60000 });
    } catch (e) {
      index.push(`goto error ${String(e).slice(0, 120)} ${url}`);
    }
    await page.waitForTimeout(3000);
    if (board === "changi" && backTo) {
      const target = new Date(backTo).getTime();
      let reached = false;
      for (let click = 0; click <= 40; click++) {
        await Promise.all(pending);
        const first = Math.min(...earliest.map((t) => new Date(t).getTime()));
        if (first <= target) {
          reached = true;
          break;
        }
        if (click === 40) break;
        const button = page.getByText(/show earlier flights/i).first();
        if (!(await button.isVisible().catch(() => false))) {
          index.push(`no earlier button after ${click} clicks ${url}`);
          break;
        }
        await button.click();
        await page.waitForTimeout(2500);
      }
      if (!reached) problems.push(`${url}: earliest flight later than ${backTo}`);
    }
    await page.waitForTimeout(1000);
    await Promise.all(pending);
    await page.close();
  }
} finally {
  await browser.close();
}
fs.writeFileSync(path.join(out, "index.txt"), index.join("\n") + "\n");
fs.writeFileSync(path.join(out, "requests.txt"), requests.join("\n") + "\n");
if (n === 0) problems.push("no answers saved");
fs.writeFileSync(path.join(out, "problems.txt"), problems.join("\n") + (problems.length ? "\n" : ""));
console.log(`${board}: ${n} answers saved in ${out}`);
if (problems.length) {
  console.error(`${board} capture incomplete: ${problems.join("; ")}`);
  process.exit(1);
}
