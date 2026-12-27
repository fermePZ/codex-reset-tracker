import test from "node:test";
import assert from "node:assert/strict";
import { credentials } from "./signature.mjs";
import { handle, readStatus } from "./index.mjs";
import { BUTTON, LATEST, KEYBOARD, latest } from "./status.mjs";

const item = {
  post: "2136995950824673692", published: "2026-12-27T01:21:52+00:00",
  original: "Plus reset got a bit stuck, but done now.\nNew one tomorrow.",
  translation: "Сброс немного задержался, но уже завершён.\nСледующий завтра.",
};
const state = {version: 1, started: item.published, events: {}, latest: item};

test("publication timestamp, original text, translation and direct X URL", () => {
  const result = latest(state);
  assert.match(result, /27 декабря 2026, 06:21:52 UTC\+5/);
  assert.ok(result.includes(item.original) && result.includes(item.translation));
  assert.ok(result.endsWith("https://x.com/thsottiaux/status/" + item.post));
  const noTranslation = latest({...state, latest: {...item, published:"2026-12-31T23:15:00Z", translation:null}});
  assert.match(noTranslation, /1 января 2027, 04:15:00 UTC\+5/);
  assert.ok(noTranslation.includes(item.original));
  assert.match(noTranslation, /Перевод пока недоступен/);
  assert.match(latest({version: 1}), /пока нет/);
});

test("persistent side-by-side keys, both routes and chat authorization", async () => {
  const {publicKey, signature} = credentials("42");
  const read = (_, clock, page) => readStatus(async () => Response.json(state), clock, page);
  assert.deepEqual(KEYBOARD.keyboard, [[{text: BUTTON}, {text: LATEST}]]);
  for (const text of [LATEST, "/latest", "/status", BUTTON]) {
    for (const id of [41, 42]) {
      const request = new Request("https://example.org/telegram", {
        method: "POST", headers: {"X-Telegram-Bot-Api-Secret-Token": signature},
        body: JSON.stringify({message: {chat: {id}, text}}),
      });
      const response = await handle(request, {PUBLIC_KEY: publicKey}, id === 41 ? assert.fail : read);
      if (id === 41) {
        assert.equal(response.status, 204);
        continue;
      }
      const reply = await response.json();
      assert.deepEqual(reply.reply_markup, KEYBOARD);
      assert.equal(reply.text, [LATEST, "/latest"].includes(text) ? latest(state) :
        "Следующий сброс лимитов пока не объявлен");
    }
  }
});

test("long texts are paginated without losing either language or breaking emoji", () => {
  const long = {...state, latest: {...item, original: "🙂".repeat(2200), translation:"ю".repeat(5200)}};
  let all = "";
  for (let page = 1; page <= 3; page++) {
    const text = latest(long, page);
    assert.ok(text.length <= 4096);
    if (page < 3) assert.ok(text.endsWith("/latest_" + (page + 1)));
    assert.ok(!/\p{Surrogate}/u.test(text));
    all += text;
  }
  assert.equal(all.match(/🙂/gu).length, 2200);
  assert.equal(all.match(/ю/g).length, 5200);
});
