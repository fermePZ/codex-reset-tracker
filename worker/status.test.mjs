import test from "node:test";
import assert from "node:assert/strict";
import { BUTTON, EMPTY, KEYBOARD, status } from "./status.mjs";
import { handle, readStatus } from "./index.mjs";
import { credentials } from "./signature.mjs";

const now = Date.parse("2026-12-27T11:15:00Z");
const base = {
  post: "2136995950824673692", published: "2026-12-27T01:21:52+00:00",
  at: "2026-12-28T00:00:00+00:00", plans: "Plus", done: false,
  kind: "deadline", sent: ["news"], day: "",
};
const state = (...events) => ({
  version: 1, started: "2026-12-27T10:55:04Z", events: { ...events },
});

test("nearest event wins without changing the state used by reminders", () => {
  const events = state({ ...base, plans: "Pro", at: "2027-01-01T10:00:00Z" }, base);
  const old = JSON.stringify(events);
  const output = status(events, now);
  assert.match(output, /Plus/);
  assert.match(output, /Не позднее — 28 декабря 2026, 05:00 UTC\+5/);
  assert.match(output, /0 дн. 12 ч 45 мин/);
  assert.match(output, /https:\/\/x.com\/thsottiaux\/status\/2136995950824673692/);
  assert.match(status(events, now + 60000), /0 дн. 12 ч 44 мин/);
  assert.equal(JSON.stringify(events), old);
});

test("days, exact and approximate times, less than one minute", () => {
  const value = state({ ...base, at: "2026-12-30T12:19:00Z", kind: "approx" });
  assert.match(status(value, now), /Ориентировочно.*\n.*3 дн. 1 ч 4 мин/);
  assert.match(status(state({...base, kind: "exact"}), Date.parse(base.at) - 1000),
    /Объявленное время.*\n.*меньше минуты/);
});

test("empty, completed, unknown, past deadline and later confirmation", () => {
  const done = { ...base, at: null, done: true, published: "2026-12-28T00:01:00Z" };
  assert.equal(status(state(), now), EMPTY);
  assert.equal(status(state(done), Date.parse(done.published)), EMPTY);
  const unknown = status(state({ ...base, at: null, kind: "unknown" }), now);
  assert.match(unknown, /время неизвестно/);
  assert.doesNotMatch(unknown, /UTC\+5|осталось/);
  assert.match(status(state(base), Date.parse(base.at)), /Подтверждения сброса пока нет/);
  assert.equal(status(state(base, done), Date.parse(done.published)), EMPTY);
  assert.equal(status(state(base), Date.parse(base.at) + 86400001), EMPTY);
});

test("uses time after fetching, handles GitHub failure without saying there is no reset", async () => {
  let time = now;
  const output = await readStatus(async () => {
    time += 60000;
    return Response.json(state(base));
  }, () => time);
  assert.match(output, /12 ч 44 мин/);
  let attempts = 0;
  assert.match(await readStatus(async () => ++attempts === 1 ? new Response("", {status: 503})
    : Response.json(state(base)), () => now), /Plus/);
  assert.match(await readStatus(async () => Response.json({})), /Не удалось/);
});

const { signature: key, publicKey: PUBLIC_KEY } = credentials("42");
const request = (text, id = 42, secret = key) => new Request("https://example.org/telegram", {
  method: "POST",
  headers: {"X-Telegram-Bot-Api-Secret-Token": secret},
  body: JSON.stringify({message: {chat: {id}, text}}),
});

test("wrong chat, bad secret and unrelated messages cannot trigger reads or replies", async () => {
  const env = {PUBLIC_KEY};
  for (const req of [request("/status", 43), request(BUTTON, 42, "b".repeat(128)),
                     request("/status", 42, ""), request("/status_extra"), request("other")]) {
    const res = await handle(req, env, () => assert.fail());
    assert.ok([403, 204].includes(res.status));
    assert.equal(await res.text(), "");
  }
});

test("both button and commands work on every call, even on a fresh instance", async () => {
  let reads = 0;
  for (const command of [BUTTON, "/status", "/start", BUTTON]) {
    const res = await handle(request(command), {PUBLIC_KEY},
      () => status(state(base), now + reads++ * 60000));
    const data = await res.json();
    assert.equal(data.chat_id, 42);
    assert.equal(data.method, "sendMessage");
    assert.deepEqual(data.reply_markup, KEYBOARD);
    assert.equal(data.reply_markup.is_persistent, true);
    assert.ok(data.text.includes((46 - reads) + " мин"));
  }
});
