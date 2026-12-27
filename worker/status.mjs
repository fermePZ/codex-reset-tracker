export const BUTTON = "⏳ До сброса лимитов";
export const LATEST = "📢 Последнее объявление";
export const KEYBOARD = {
  keyboard: [[{ text: BUTTON }, { text: LATEST }]],
  resize_keyboard: true, is_persistent: true, one_time_keyboard: false,
};
export const EMPTY = "Следующий сброс лимитов пока не объявлен";
const DAY = 86400000;
const MONTHS = "января февраля марта апреля мая июня июля августа сентября октября ноября декабря".split(" ");
const PREFIX = { exact: "Объявленное время", deadline: "Не позднее", approx: "Ориентировочно" };

export function isCommand(message) {
  const text = message?.text?.trim();
  return text === BUTTON || text === "/status" || text === "/start" || latestPage(text) !== 0;
}

export function latestPage(text) {
  if (text === LATEST || text === "/latest") return 1;
  const match = /^\/latest_([1-9]\d{0,3})$/.exec(text);
  return match ? Number(match[1]) : 0;
}

function dateTime(instant, seconds = false) {
  const date = new Date(instant + 5 * 3600000);
  const time = date.toISOString().slice(11, seconds || date.getUTCSeconds() ? 19 : 16);
  return [date.getUTCDate(), MONTHS[date.getUTCMonth()], date.getUTCFullYear() + ",", time, "UTC+5"].join(" ");
}

export function latest(state, page = 1) {
  if (state?.version !== 1) throw Error("Invalid state");
  const item = state.latest;
  if (!item) return "Объявлений о сбросе лимитов Codex пока нет.";
  if (!/^\d{1,22}$/.test(item.post) || !Number.isFinite(Date.parse(item.published)) ||
      typeof item.original !== "string" || !item.original.trim()) throw Error("Invalid announcement");
  const header = LATEST + " · @thsottiaux\n" + dateTime(Date.parse(item.published), true);
  const url = "https://x.com/thsottiaux/status/" + item.post;
  const body = "Оригинал\n" + item.original + "\n\n" +
    (item.translation?.trim() ? "Перевод\n" + item.translation : "Перевод пока недоступен.");
  if ((header + body + url).length + 4 <= 4096) return [header, body, url].join("\n\n");
  // Telegram allows one method per webhook response. Page long posts without dropping text.
  const pages = [];
  for (let start = 0; start < body.length;) {
    let end = Math.min(start + 3800, body.length);
    if (end < body.length) {
      const space = Math.max(body.lastIndexOf(" ", end), body.lastIndexOf("\n", end));
      if (space > start + 3000) end = space + 1;
      else if (/[\uD800-\uDBFF]/.test(body[end - 1])) end--;
    }
    pages.push(body.slice(start, end));
    start = end;
  }
  if (page > pages.length) page = 1;
  const next = page < pages.length ? "\n\nЧитать дальше → /latest_" + (page + 1) : "";
  return [header + " · " + page + "/" + pages.length, pages[page-1], url].join("\n\n") + next;
}

function countdown(delta) {
  const total = Math.floor(delta / 60000);
  if (!total) return "меньше минуты";
  return Math.floor(total / 1440) + " дн. " + Math.floor(total / 60) % 24 + " ч " + total % 60 + " мин";
}

function superseded(event, events) {
  // A later completion can settle a past announcement, never a future one.
  return events.some(other => other.done &&
    (other.plans === event.plans || other.plans === "все тарифы") &&
    other.publishedMs > event.publishedMs &&
    (event.atMs === null || other.publishedMs >= event.atMs));
}

export function status(state, now = Date.now()) {
  if (state?.version !== 1 || !state.started || !state.events || Array.isArray(state.events)
      || typeof state.events !== "object") throw Error("Invalid state");
  const events = Object.values(state.events).map(e => {
    const publishedMs = Date.parse(e.published);
    const atMs = e.at === null ? null : Date.parse(e.at);
    if (!Number.isFinite(publishedMs) || !/^\d{1,22}$/.test(e.post) ||
        typeof e.plans !== "string" || typeof e.done !== "boolean" ||
        (atMs !== null && (!Number.isFinite(atMs) || !Object.hasOwn(PREFIX, e.kind)))) {
      throw Error("Invalid event");
    }
    return { ...e, atMs, publishedMs };
  });
  const active = events.filter(e => !e.done && e.publishedMs <= now);
  const upcoming = active.filter(e => e.atMs > now).sort((a, b) => a.atMs - b.atMs);
  const unknown = active.filter(e => e.atMs === null && now - e.publishedMs <= DAY && !superseded(e, events))
    .sort((a, b) => b.publishedMs - a.publishedMs);
  const past = active.filter(e => e.atMs !== null && e.atMs <= now && now - e.atMs <= DAY && !superseded(e, events))
    .sort((a, b) => b.atMs - a.atMs);
  const e = upcoming[0] ?? unknown[0] ?? past[0];
  if (!e) return EMPTY;
  const lines = [e.atMs !== null && e.atMs <= now ? EMPTY + ".\n\nПредыдущее объявление Codex" :
    "⏳ Ближайший сброс лимитов Codex", "Тариф — " + e.plans];
  if (e.atMs === null) {
    if (e.day) lines.push("Дата у автора — " + e.day + ".");
    lines.push("Точное время неизвестно. Рассчитать остаток пока нельзя.");
  } else {
    lines.push(PREFIX[e.kind] + " — " + dateTime(e.atMs));
    lines.push(e.atMs > now ? "До указанного времени осталось " + countdown(e.atMs - now) + "." :
      "Объявленный срок прошёл. Подтверждения сброса пока нет.");
  }
  lines.push("https://x.com/thsottiaux/status/" + e.post);
  return lines.join("\n");
}

export function reply(chatId, text) {
  return { method: "sendMessage", chat_id: chatId, text, reply_markup: KEYBOARD,
    link_preview_options: { is_disabled: true } };
}
