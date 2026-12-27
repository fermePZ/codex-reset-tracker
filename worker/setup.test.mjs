import test from "node:test";
import assert from "node:assert/strict";
import { setup } from "./setup.mjs";
import { handle } from "./index.mjs";

test("Telegram registration, Ed25519 authorization and chat keyboard work together", async () => {
  const env = { MODE: "enable", TELEGRAM_CHAT_ID: "123456789", TELEGRAM_BOT_TOKEN: "fake-token" };
  let registration, commands, keyboard;
  const lines = [];
  const api = async (url, opts) => {
    const data = JSON.parse(opts.body);
    switch (url.split("/").pop()) {
      case "getWebhookInfo":
        return Response.json({ok: true, result: {url: registration?.url ?? "", pending_update_count: 0}});
      case "setWebhook": registration = data; break;
      case "setMyCommands": commands = data; break;
      case "sendMessage": keyboard = data; break;
      default: assert.fail("Unexpected method");
    }
    return Response.json({ok: true, result: true});
  };
  const log = line => lines.push(line);
  await setup(env, api, log);
  await setup({...env, MODE: "keyboard"}, api, log);
  assert.equal(commands.scope.chat_id, 123456789);
  assert.equal(commands.commands[0].command, "status");
  assert.equal(commands.commands[1].command, "latest");
  assert.equal(keyboard.reply_markup.keyboard[0][1].text, "📢 Последнее объявление");
  assert.equal(keyboard.chat_id, env.TELEGRAM_CHAT_ID);
  assert.equal(registration.drop_pending_updates, false);
  for (const secret of [env.TELEGRAM_BOT_TOKEN, env.TELEGRAM_CHAT_ID, registration.secret_token])
    assert.equal(lines.join("").includes(secret), false);
  const PUBLIC_KEY = lines[0].split("=")[1];
  for (const id of [123456789, 123456780]) {
    const request = new Request(registration.url, {
      method: "POST",
      headers: {"X-Telegram-Bot-Api-Secret-Token": registration.secret_token},
      body: JSON.stringify({message: {chat: {id}, text: keyboard.reply_markup.keyboard[0][0].text}}),
    });
    const response = await handle(request, {PUBLIC_KEY}, () => "OK");
    assert.equal(response.status, id === 123456789 ? 200 : 204);
  }
});

test("do not replace someone else's webhook", async () => {
  const env = { MODE: "enable", TELEGRAM_CHAT_ID: "42", TELEGRAM_BOT_TOKEN: "fake" };
  const api = async () => Response.json({ok: true, result: {url: "https://example.org/other"}});
  await assert.rejects(setup(env, api, () => {}), /Existing webhook/);
});
