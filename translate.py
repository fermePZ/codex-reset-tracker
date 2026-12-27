"""Translate the persisted post after alert delivery. No translation service or API key."""
import argparse
import hashlib
import re
import subprocess
import sys
import tempfile
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from urllib.request import Request, urlopen
from http.client import HTTPException

from latest import translation_due
from storage import BranchStore, FileStore

MODEL_URLS = (
    "https://huggingface.co/shethjenil/argostranslate/resolve/"
    "dbf229d6675e9ea11aeeb364a8d55fc81418d531/translate-en_ru.argosmodel",
    "https://argos-net.com/v1/translate-en_ru-1_9.argosmodel",
)
MODEL_HASH = "591d743ae103752b88ffc38785c50421320f4eff93c8967e0d3d2e14d4e27811"
# Exact sentence matches only. Do not reuse a translation if a time or plan changes.
REVIEWED = {
    "Plus reset got a bit stuck, but done now.":
        "Сброс лимитов для Plus немного задержался, но теперь всё готово.",
    "Tomorrow there is another one to celebrate the holidays.":
        "Завтра в честь праздников мы ещё раз сбросим лимиты.",
    "Lands by 4pm PST.": "Сброс произойдёт не позднее 16:00 по тихоокеанскому времени (PST).",
    "Mostly propagated.": "У большинства пользователей лимиты уже обновились.",
    "Second reset landing tomorrow by 4pm PST.":
        "Второй сброс произойдёт завтра не позднее 16:00 по тихоокеанскому времени (PST).",
    "Enjoy the holidays.": "Хороших праздников!",
    "Reset landed.": "Лимиты сброшены.",
    "Sorry everyone!": "Приносим всем извинения!",
}


def prepare(text):
    """Expand terse launch jargon before translation and normalize AM/PM without changing zones."""
    def hour(m):
        h = int(m[1]) % 12 + (12 if m[3].lower() == "pm" else 0)
        return f"{h:02}:{m[2] or '00'}"
    text = re.sub(r"\b(1[0-2]|0?[1-9])(?::([0-5]\d))?\s*([ap]m)\b", hour, text, flags=re.I)
    text = re.sub(r"\brate limits?\b", "usage limits", text, flags=re.I)
    text = re.sub(r"\blimits reset (?=tomorrow|today|at|in |by |on )", "limits will be reset ", text, flags=re.I)
    text = re.sub(r"\b(?:the )?(Plus|Pro|Free|Business|Enterprise|Edu|Team) reset\b",
                  r"the reset of usage limits for \1", text)
    text = re.sub(r"\b(the|another|second|next|a) reset\b(?! of)", r"\1 reset of usage limits", text, flags=re.I)
    text = re.sub(r"^lands? ", "The reset of usage limits will happen ", text, flags=re.I)
    text = re.sub(r"\b(should|will|might|to) land\b", r"\1 happen", text, flags=re.I)
    text = re.sub(r"\b(lands|landing)\b", "will happen", text, flags=re.I)
    return re.sub(r"\bby (?=\d{1,2}:|tomorrow|noon|midnight)", "no later than ", text, flags=re.I)


def polish(text):
    text = re.sub(r"\bперезагрузки\b", "процедуры сброса", text, flags=re.I)
    text = re.sub(r"\bперезагрузк(а|у|е|ой)\b", r"процедур\1 сброса", text, flags=re.I)
    text = re.sub(r"(?i)процедура сброса лимитов использования", "процедура сброса лимитов", text)
    text = re.sub(r"(?i)ограничения на использование|ограничения использования", "лимиты", text)
    text = re.sub(r"\bКодекс(?:а|у|ом|е)?\b", "Codex", text)
    text = re.sub(r"(?i)сброс ограничений на использование", "сброс лимитов", text)
    text = re.sub(r"(?i)ограничения (?=Codex|Pro|Plus)", "лимиты ", text)
    text = re.sub(r"\bПТ\b", "PT", text)
    text = re.sub(r"(?i)лимит(ов|ы|ам|ами|ах) использования", r"лимит\1", text)
    return text[:1].upper() + text[1:]


def download_model(archive):
    for url in MODEL_URLS:
        digest = hashlib.sha256()
        try:
            request = Request(url, headers={"User-Agent": "CodexResetTracker/1.0"})
            with urlopen(request, timeout=30) as response, archive.open("wb") as target:
                while chunk := response.read(1024 * 1024):
                    if target.tell() + len(chunk) > 200_000_000:
                        break
                    digest.update(chunk)
                    target.write(chunk)
            if digest.hexdigest() == MODEL_HASH:
                return
        except (OSError, HTTPException):
            continue
    raise ValueError("No verified translation model available")


def load_model(directory):
    try:
        import ctranslate2
        import sentencepiece
    except ImportError:
        subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", "--disable-pip-version-check",
                        "--target", str(directory / "libs"), "--only-binary=:all:",
                        "-r", str(Path(__file__).with_name("requirements-translation.txt"))],
                       check=True, timeout=85)
        sys.path.insert(0, str(directory / "libs"))
        import ctranslate2
        import sentencepiece
    archive = directory / "model.zip"
    download_model(archive)
    with zipfile.ZipFile(archive) as package:
        package.extractall(directory)
    return engine(directory / "translate-en_ru-1_9", ctranslate2, sentencepiece)


def engine(directory, ct, sp):
    tokenizer = sp.SentencePieceProcessor(model_file=str(directory / "sentencepiece.model"))
    translator = ct.Translator(str(directory / "model"), device="cpu", intra_threads=2)

    def convert(source):
        tokens = tokenizer.encode(prepare(source), out_type=str)
        if not tokens or len(tokens) > 400:
            raise ValueError("Sentence too long")
        result = translator.translate_batch([tokens], beam_size=5, max_decoding_length=512)[0]
        output = polish(tokenizer.decode(result.hypotheses[0]).strip())
        if not output or len(result.hypotheses[0]) >= 512:
            raise ValueError("Incomplete translation")
        return output

    return convert


def translate(original, loader=load_model):
    parts = []
    convert = None
    with tempfile.TemporaryDirectory() as temp:
        for part in re.split(r"(\n+|(?<=[.!?]) +|https?://\S+)", original):
            if part in REVIEWED:
                parts.append(REVIEWED[part])
            elif not re.search("[a-zA-Z]", part) or part.startswith(("http://", "https://")):
                parts.append(part)
            else:
                if convert is None:
                    convert = loader(Path(temp))
                translated = convert(part)
                # Omitted numbers or plans can reverse the meaning of a reset notice.
                for field in re.findall(r"\d+(?::\d\d)?|\b(?:PST|PDT|PT|UTC|Plus|Pro|Codex)\b", prepare(part)):
                    if field not in translated:
                        raise ValueError("Missing announcement detail")
                parts.append(translated)
    text = "".join(parts).strip()
    if not re.search("[а-яА-ЯёЁ]", text):
        raise ValueError("No Russian translation")
    return text


def update_translation(store, now, convert=translate):
    state = store.load()
    if not translation_due(state, now):
        return
    item = state["latest"]
    item["attempted"] = now.isoformat()
    store.save(state)
    try:
        item["translation"] = convert(item["original"])
    except Exception as error:
        print("Перевод недоступен. Повтор через час.", type(error).__name__)
        return
    store.save(state)
    print("Перевод сохранён.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--git-state", action="store_true")
    args = parser.parse_args()
    update_translation(BranchStore() if args.git_state else FileStore("state.json"), datetime.now(UTC))
