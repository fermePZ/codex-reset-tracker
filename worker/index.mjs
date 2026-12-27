import { isCommand, reply, status } from "./status.mjs";

const STATE = "https://raw.githubusercontent.com/fermePZ/codex-reset-tracker/tracker-state/state.json";
const FALLBACK = "https://api.github.com/repos/fermePZ/codex-reset-tracker/contents/state.json?ref=tracker-state";
const encoder = new TextEncoder();

// Only the SHA-256 verifier is deployed. The two inputs arrive together from Telegram.
export async function verifier(secret, chatId) {
  const bytes = encoder.encode(secret + "\n" + chatId);
  const digest = new Uint8Array(await crypto.subtle.digest("SHA-256", bytes));
  return Array.from(digest, b => b.toString(16).padStart(2, "0")).join("");
}

export async function readStatus(get = fetch, clock = Date.now) {
  for (const url of [STATE + "?minute=" + Math.floor(clock()/60000), FALLBACK]) {
    try {
      const result = await get(url, {
        headers: { "User-Agent": "codex-reset-tracker", "Accept": "application/vnd.github.raw+json" },
        signal: AbortSignal.timeout(3200), redirect: "error",
      });
      if (!result.ok) continue;
      const state = await result.json();
      return status(state, clock());
    } catch { /* use the independent GitHub endpoint */ }
  }
  return "Не удалось получить данные о сбросах. Попробуйте ещё раз через минуту.";
}

export async function handle(request, env, read = readStatus) {
  if (new URL(request.url).pathname !== "/telegram" || request.method !== "POST")
    return new Response(null, {status: 404});
  const secret = request.headers.get("X-Telegram-Bot-Api-Secret-Token");
  if (!/^[a-f0-9]{64}$/.test(secret ?? "") || !env.VERIFIER)
    return new Response(null, {status: 403});
  if (Number(request.headers.get("content-length")) > 256000)
    return new Response(null, {status: 413});
  const update = await request.json().catch(() => null);
  const message = update?.message;
  const chatId = message?.chat?.id;
  if (!Number.isSafeInteger(chatId) || !isCommand(message)
      || (await verifier(secret, chatId)) !== env.VERIFIER)
    return new Response(null, {status: 204});
  return Response.json(reply(chatId, await read()), { headers: { "Cache-Control": "no-store" } });
}

export default { fetch: (request, env) => handle(request, env) };
