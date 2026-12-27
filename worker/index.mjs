import { isCommand, latest, latestPage, reply, status } from "./status.mjs";

const STATE = "https://raw.githubusercontent.com/fermePZ/codex-reset-tracker/tracker-state/state.json";
const FALLBACK = "https://api.github.com/repos/fermePZ/codex-reset-tracker/contents/state.json?ref=tracker-state";
const encoder = new TextEncoder();

// The header is a signature for the configured chat. Only the public key is deployed.
async function authorized(publicKey, signature, chatId) {
  const bytes = hex => Uint8Array.from(hex.match(/../g), pair => parseInt(pair, 16));
  const key = await crypto.subtle.importKey("spki", bytes(publicKey), "Ed25519", false, ["verify"]);
  return crypto.subtle.verify("Ed25519", key, bytes(signature), encoder.encode("codex-status/v1/" + chatId));
}

export async function readStatus(get = (url, opts) => fetch(url, opts), clock = Date.now, page = 0) {
  for (const url of [STATE + "?minute=" + Math.floor(clock()/60000), FALLBACK]) {
    try {
      const result = await get(url, {
        headers: { "User-Agent": "codex-reset-tracker", "Accept": "application/vnd.github.raw+json" },
        signal: AbortSignal.timeout(3200), redirect: "manual",
      });
      if (!result.ok) continue;
      const state = await result.json();
      return page ? latest(state, page) : status(state, clock());
    } catch { /* use the independent GitHub endpoint */ }
  }
  return "Не удалось получить данные о сбросах. Попробуйте ещё раз через минуту.";
}

export async function handle(request, env, read = readStatus) {
  if (new URL(request.url).pathname !== "/telegram" || request.method !== "POST")
    return new Response(null, {status: 404});
  const secret = request.headers.get("X-Telegram-Bot-Api-Secret-Token");
  if (!/^[a-f0-9]{128}$/.test(secret ?? "") || !env.PUBLIC_KEY)
    return new Response(null, {status: 403});
  if (Number(request.headers.get("content-length")) > 256000)
    return new Response(null, {status: 413});
  const update = await request.json().catch(() => null);
  const message = update?.message;
  const chatId = message?.chat?.id;
  if (!Number.isSafeInteger(chatId) || typeof message.text !== "string" || !isCommand(message)
      || !(await authorized(env.PUBLIC_KEY, secret, chatId)))
    return new Response(null, {status: 204});
  const text = await read(undefined, undefined, latestPage(message.text.trim()));
  return Response.json(reply(chatId, text), { headers: { "Cache-Control": "no-store" } });
}

export default { fetch: (request, env) => handle(request, env) };
