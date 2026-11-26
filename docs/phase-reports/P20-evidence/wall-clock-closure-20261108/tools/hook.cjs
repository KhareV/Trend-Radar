// Scratch-only Node preload: advances Date by TR_SIM_OFFSET_MS in Node processes and in every Playwright page (host clock untouched).
const WORKER = /playwright[\\/]lib[\\/]worker[\\/]workerProcessEntry/.test(process.argv[1] || "");   // test workers only (TEST_WORKER_INDEX is set too late to use): servers keep the real clock
const OFF = WORKER ? Number(process.env.TR_SIM_OFFSET_MS || 0) : 0;
if (OFF) {
  const RD = Date;
  class SD extends RD { constructor(...a) { if (a.length) super(...a); else super(RD.now() + OFF); } static now() { return RD.now() + OFF; } }
  global.Date = SD;
}
const Module = require("module");
const original = Module.prototype.require;
const REAL = "/Users/Home/Downloads/trendradar-milestone-1/Trend-Radar/frontend/node_modules/@playwright/test";
let wrapper = null;
const pageShim = (off) => { const RD = Date; class SD extends RD { constructor(...a) { if (a.length) super(...a); else super(RD.now() + off); } static now() { return RD.now() + off; } } window.Date = SD; };
Module.prototype.require = function (request) {
  if (OFF && request === "@playwright/test" && this.filename && this.filename.includes("/frontend/tests/")) {
    if (!wrapper) {
      const real = original.call(module, REAL);
      const test = real.test.extend({ page: async ({ page }, use) => { await page.addInitScript(`(${pageShim.toString()})(${OFF})`); await use(page); } });
      wrapper = { ...real, test };
    }
    return wrapper;
  }
  return original.apply(this, arguments);
};
