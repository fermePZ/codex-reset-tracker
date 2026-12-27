import { credentials } from "./signature.mjs";
import { BUTTON, LATEST, reply } from "./status.mjs";

const HOOK = "https://codex-reset-status-fermepz.fermepz.workers.dev/telegram";

export async function setup(env, post = fetch, log = console.log) {
  const token = env.TELEGRAM_BOT_TOKEN.trim();
  const chat = env.TELEGRAM_CHAT_ID.trim();
  const mode = env.MODE;
  if (!token || !/^-?[1-9]\d*$/.test(chat) || !["check","enable","keyboard"].includes(mode))
    throw Error("Configuration");
  const api = async (method, body = {}) => {
    const response = await post("https://api.telegram.org/bot" + token + "/" + method, {
      method: "POST", redirect: "error", signal: AbortSignal.timeout(15000),
      headers: {"Content-Type": "application/json"}, body: JSON.stringify(body),
    });
    if (!response.ok) {
      log("Telegram HTTP", response.status, method);
      throw Error("Telegram failed");
    }
    const result = await response.json();
    if (result.ok !== true) throw Error("Telegram failed");
    return result.result;
  };

  const current = await api("getWebhookInfo");
  if (current.url && current.url !== HOOK) {
    log("Refusing to overwrite an unrelated webhook");
    throw Error("Existing webhook");
  }
  if (mode === "enable") {
    // Random Ed25519 key pair. Only the unrelated public key is shown in Actions.
    // The signing key never leaves this process. The signature goes only to Telegram.
    const { publicKey, signature } = credentials(chat);
    log("ED25519_PUBLIC_KEY=" + publicKey);
    await api("setWebhook", {url: HOOK, secret_token: signature, allowed_updates: ["message"],
      max_connections: 3, drop_pending_updates: false});
  }
  const info = await api("getWebhookInfo");
  if (info.url !== HOOK) throw Error("Wrong webhook");
  if (mode === "enable" || mode === "keyboard") {
    await api("setMyCommands", {scope: {type: "chat", chat_id: Number(chat)},
      commands: [{command: "status", description: "Сколько осталось до сброса лимитов Codex"},
                 {command: "latest", description: "Последнее объявление Tibo с переводом"}]});
  }
  log("Webhook OK. Pending updates:", Number(info.pending_update_count));
  if (info.last_error_date) log("Last webhook error time:", Number(info.last_error_date));
  if (mode === "keyboard") {
    const {method, ...body} = reply(chat, "Теперь можно прочитать последнее объявление Tibo с переводом.\n\n" +
      BUTTON + " — /status\n" + LATEST + " — /latest");
    await api(method, body);
    log("Keyboard sent");
  }
}

if (process.argv[1]?.endsWith("setup.mjs")) {
  setup(process.env).catch(() => {
    console.error("Setup failed. Check Telegram access and configuration.");
    process.exitCode = 1;
  });
}
