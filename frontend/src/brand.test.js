import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

test("brand colours are cream on near-black", () => {
  const css = readFileSync(new URL("./styles.css", import.meta.url), "utf8");
  assert.match(css, /#F5F0E6/i);
  assert.match(css, /#0B0D10/i);
});
