import assert from "node:assert/strict";
import { test } from "node:test";

import { limitText, nextMonth, parseLimit } from "./limit";

test("reads the amounts people type", () => {
  const amounts = { "10": 10, " 25.50 ": 25.5, "$5": 5, "$ 0.75": 0.75, "1,000": 1000, "12,345.60": 12345.6, "250000": 250000 };
  for (const [text, usd] of Object.entries(amounts)) assert.deepEqual(parseLimit(text), { ok: true, usd }, text);
});

test("empty means no limit", () => {
  for (const text of ["", "   ", "$"]) assert.deepEqual(parseLimit(text), { ok: true, usd: null }, text);
});

test("rejects anything it could misread", () => {
  const wrong = ["10,50", "1,00", "1.234", "-5", "ten", "1e3", "0x10", "10 20", "5$", "9999999", "Infinity", ".5", "1,000,000", "0", "0.00"];
  for (const text of wrong) assert.equal(parseLimit(text).ok, false, text);
});

test("a saved limit comes back as it was typed", () => {
  for (const text of ["10", "25.50", "0.75", ""]) {
    const parsed = parseLimit(text);
    assert.ok(parsed.ok);
    assert.equal(limitText(parsed.usd), text);
  }
});

test("starts over on the first of the next month, in UTC", () => {
  assert.equal(nextMonth(new Date("2026-12-25T10:00:00Z")), "January 1");
  assert.equal(nextMonth(new Date("2026-01-31T23:59:59Z")), "February 1");
  assert.equal(nextMonth(new Date("2026-11-30T23:30:00-05:00")), "January 1"); // already December in UTC
});
