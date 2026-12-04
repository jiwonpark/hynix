const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const root = path.join(__dirname, "..");
const tab = require(path.join(root, "upbit-book-tab.js"));
const html = fs.readFileSync(path.join(root, "index.html"), "utf8");
const source = fs.readFileSync(path.join(root, "upbit-book-tab.js"), "utf8");

assert.equal(tab.formatSignedPct(0.0123), "+1.23%");
assert.equal(tab.formatSignedPct(-0.0463), "-4.63%");
assert.equal(tab.formatSignedPct(null), "—");
assert.equal(tab.formatFlowKrw(2_500_000), "+2.5m");
assert.equal(tab.formatFlowKrw(-840_000), "-840k");
assert.equal(tab.formatFlowKrw(0), "0");

assert.ok(html.includes('id="navTabUpbitBook"'));
assert.ok(html.includes('id="tabContentUpbitBook"'));
assert.ok(html.includes("upbit-book-tab.js"));
assert.ok(html.includes('savedTab === "upbitBook"'));
assert.ok(html.includes("upbitbook:"));
assert.ok(source.includes("api/upbit/book-pressure"));
assert.ok(source.includes("No orders"));
assert.equal(source.includes("/api/order"), false);
assert.equal(typeof tab.onTabActivated, "function");
assert.equal(typeof tab.onTabDeactivated, "function");

console.log("upbit book tab ok");
