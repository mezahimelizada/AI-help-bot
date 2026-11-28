"""Telegram assistant that recommends AI models and tools for a described task."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

import requests
from bs4 import BeautifulSoup
from dotenv import load_dotenv
from google import genai
from google.genai import types
from telegram import BotCommand, Update
from telegram.constants import ChatAction
from telegram.error import TelegramError
from telegram.ext import Application, CommandHandler, ContextTypes, MessageHandler, filters

load_dotenv()
logging.basicConfig(
    format="%(asctime)s %(levelname)s %(name)s: %(message)s", level=logging.INFO
)
logger = logging.getLogger("arena-advisor")

ARENA_URL = "https://arena.ai/leaderboard"
SYSTEM_PROMPT = """Sən AI model və alət seçimi üzrə qısa məsləhətçi botsan. Cavab Azərbaycan dilində, maksimum 180 söz olsun. Markdown ulduzları işlətmə; sadə mətn və emoji başlıqlarından istifadə et.

Hər /recommend üçün SÖHBƏT bölməsindəki SON İSTİFADƏÇİ MESAJI cari tapşırıqdır; əvvəlki mesajları yalnız tapşırıqla bağlı kontekst kimi istifadə et, köhnə tapşırığa cavab vermə. Hər tapşırıq üçün uyğun və fərqli tövsiyələr ver; eyni ümumi siyahını təkrarlama.

Tapşırığı bir cümlə ilə ümumiləşdir. Dəqiq 3 model və 3 alət tövsiyə et; hərəsinə yalnız bir qısa səbəb yaz. Task-fit-i Arena reytinqindən ayır. Yalnız verilən Arena məlumatında olan sıra/balı göstər, yoxdursa “Arena məlumatı tapılmadı” de. Cari qiymət, API və pulsuz limit məlum deyilsə təxmin etmə; qeyri-müəyyən olduğunu bildir. API açarı istəmə.

Format:
🧩 Tapşırıq: ...
🏆 Modellər: 1) ... 2) ... 3) ...
🧰 Alətlər: 1) ... 2) ... 3) ...
✅ Seçim: ...
🔎 Mənbələr: Arena linki və yalnız təsdiqlənmiş keçidlər"""

client = (
    genai.Client(
        api_key=os.getenv("GEMINI_API_KEY"),
        http_options=types.HttpOptions(
            retry_options=types.HttpRetryOptions(
                attempts=2,
                initial_delay=0.5,
                max_delay=2.0,
                http_status_codes=[503],
            )
        ),
    )
    if os.getenv("GEMINI_API_KEY")
    else None
)
MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
FALLBACK_MODEL = os.getenv("GEMINI_FALLBACK_MODEL", "gemini-3.8-flash")
USE_SEARCH = os.getenv("GEMINI_USE_SEARCH", "false").strip().lower() in {"1", "true", "yes"}
# In-memory chat history is intentionally temporary and is cleared with /reset or restart.
HISTORY: dict[int, list[dict[str, str]]] = defaultdict(list)
MESSAGE_ID_FILE = Path(__file__).with_name(".chat_message_ids.json")


def load_message_ids() -> dict[int, list[dict[str, int | float]]]:
    try:
        raw = json.loads(MESSAGE_ID_FILE.read_text(encoding="utf-8"))
        return {int(chat_id): records for chat_id, records in raw.items()}
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, TypeError, AttributeError) as exc:
        logger.warning("Could not load tracked message IDs: %s", exc)
        return {}


CHAT_MESSAGE_IDS: dict[int, list[dict[str, int | float]]] = load_message_ids()


def save_message_ids() -> None:
    try:
        temp_file = MESSAGE_ID_FILE.with_suffix(".tmp")
        payload = {str(chat_id): records for chat_id, records in CHAT_MESSAGE_IDS.items()}
        temp_file.write_text(json.dumps(payload), encoding="utf-8")
        temp_file.replace(MESSAGE_ID_FILE)
    except OSError as exc:
        logger.warning("Could not save tracked message IDs: %s", exc)


def remember_message(chat_id: int, message_id: int) -> None:
    records = CHAT_MESSAGE_IDS.setdefault(chat_id, [])
    if not any(int(record["id"]) == message_id for record in records):
        records.append({"id": message_id, "time": time.time()})
        save_message_ids()


def remember_incoming(update: Update) -> None:
    if update.effective_chat and update.effective_message:
        remember_message(update.effective_chat.id, update.effective_message.message_id)


async def tracked_reply(update: Update, text: str, **kwargs: Any) -> Any:
    sent = await update.message.reply_text(text, **kwargs)
    if update.effective_chat:
        remember_message(update.effective_chat.id, sent.message_id)
    return sent


def fetch_arena_leaderboard() -> tuple[list[dict[str, str]], str]:
    """Best-effort extraction of visible leaderboard rows from Arena's public page.

    Arena may change its page structure. On failure, return no rankings instead of
    fabricating a position; the assistant still gives task-fit recommendations.
    """
    try:
        response = requests.get(
            ARENA_URL,
            headers={"User-Agent": "Mozilla/5.0 (compatible; ArenaAdvisor/1.0)"},
            timeout=(3, 5),
        )
        response.raise_for_status()
        soup = BeautifulSoup(response.text, "html.parser")
        rows: list[dict[str, str]] = []
        for table in soup.find_all("table"):
            headers = [cell.get_text(" ", strip=True).lower() for cell in table.find_all("th")]
            for tr in table.find_all("tr"):
                cells = [cell.get_text(" ", strip=True) for cell in tr.find_all(["td", "th"])]
                if len(cells) < 2 or not any(re.search(r"\d", cell) for cell in cells[:2]):
                    continue
                rows.append({"row": " | ".join(cells)[:250], "headers": " | ".join(headers)[:200]})
        if not rows:
            # Some renders expose leaderboard values in embedded JSON instead of tables.
            text = soup.get_text(" ", strip=True)
            return [], f"Arena page loaded, but no table rows were exposed. Page excerpt: {text[:5000]}"
        return rows[:8], ""
    except (requests.RequestException, ValueError) as exc:
        logger.warning("Arena leaderboard fetch failed: %s", exc)
        return [], f"Leaderboard fetch failed: {type(exc).__name__}."


def make_prompt(
    history_snapshot: list[dict[str, str]], rankings: list[dict[str, str]], note: str
) -> str:
    current_task = history_snapshot[-1]["text"][:500]
    context = history_snapshot[-4:-1]
    dialogue = "\n".join(f"{item['role']}: {item['text'][:500]}" for item in context)
    if rankings:
        rank_data = json.dumps(rankings, ensure_ascii=False)
        status = "Aşağıdakı sıra rəsmi Arena səhifəsindən bu sorğu zamanı götürülmüş görünən cədvəl sətirləridir. Sətirləri kateqoriya və mövqeyə uyğunlaşdır; təsdiqlənməyən məlumatı dəqiq fakt kimi göstərmə."
    else:
        rank_data = "[]"
        status = f"Rəsmi Arena reytinq cədvəlindən mövqe oxuna bilmədi ({note[:300]}). Modelin rank və score göstəricisini uydurma."
    return (
        f"{SYSTEM_PROMPT}\n\nSON İSTİFADƏÇİ MESAJI — CARİ TAPŞIRIQ:\n{current_task}"
        f"\n\nƏVVƏLKİ SÖHBƏT — yalnız kontekst üçün:\n{dialogue or '(yoxdur)'}"
        f"\n\nARENA MƏLUMATI:\n{status}\n{rank_data}\n\nRəsmi Arena mənbəsi: {ARENA_URL}"
    )


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    remember_incoming(update)
    if update.effective_chat:
        HISTORY[update.effective_chat.id].clear()
    await tracked_reply(
        update,
        "Salam! Layihə ideyanı və ya həll etmək istədiyin tapşırığı yaz. "
        "Mən söhbəti təhlil edib uyğun AI modelləri, Arena reytinqləri və alətləri tövsiyə edəcəyəm.\n\n"
        "/recommend — tövsiyələri hazırla\n/reset və /clear — söhbət kontekstini təmizlə"
    )


async def reset(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    remember_incoming(update)
    if update.effective_chat:
        HISTORY[update.effective_chat.id].clear()
    await tracked_reply(
        update,
        "Botun yaddaşındakı söhbət konteksti təmizləndi. Telegram-da görünən mesajlar qalır."
    )


async def clear_chat(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_chat or not update.message:
        return
    chat_id = update.effective_chat.id
    remember_incoming(update)
    HISTORY[chat_id].clear()

    records = CHAT_MESSAGE_IDS.pop(chat_id, [])
    cutoff = time.time() - 48 * 60 * 60
    eligible = [record for record in records if float(record.get("time", 0)) >= cutoff]
    too_old = len(records) - len(eligible)
    deleted = 0
    failed = 0

    for offset in range(0, len(eligible), 100):
        batch = eligible[offset : offset + 100]
        message_ids = [int(record["id"]) for record in batch]
        try:
            await context.bot.delete_messages(chat_id=chat_id, message_ids=message_ids)
            deleted += len(batch)
        except TelegramError as exc:
            logger.warning("Bulk chat clear failed; trying messages individually: %s", exc)
            for message_id in message_ids:
                try:
                    await context.bot.delete_message(chat_id=chat_id, message_id=message_id)
                    deleted += 1
                except TelegramError as delete_exc:
                    logger.info("Could not delete message %s: %s", message_id, delete_exc)
                    failed += 1

    save_message_ids()
    # Leave the chat empty after a complete clear. Only report when Telegram
    # could not delete some tracked messages.
    if too_old or failed:
        summary = f"{deleted} izlənən mesaj silindi; bot yaddaşı təmizləndi."
        if too_old:
            summary += f" {too_old} mesaj 48 saatlıq Telegram limitini keçdiyi üçün qaldı."
        if failed:
            summary += f" {failed} mesajı Telegram silməyə icazə vermədi."
        sent = await context.bot.send_message(chat_id=chat_id, text=summary)
        remember_message(chat_id, sent.message_id)


async def collect_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_chat or not update.message or not update.message.text:
        return
    remember_incoming(update)
    history = HISTORY[update.effective_chat.id]
    history.append({"role": "İstifadəçi", "text": update.message.text[:500]})
    del history[:-4]
    await tracked_reply(update, "Qeyd etdim. Ətraflı tövsiyəni almaq üçün /recommend yaz.")


def is_quota_error(exc: Exception) -> bool:
    """Recognize Gemini quota/rate-limit responses without depending on SDK internals."""
    return getattr(exc, "status_code", None) == 429 or "429" in str(exc) or "RESOURCE_EXHAUSTED" in str(exc)


def is_temporary_unavailable_error(exc: Exception) -> bool:
    """Recognize temporary Gemini/model overload responses."""
    return (
        getattr(exc, "status_code", None) == 503
        or "503" in str(exc)
        or "UNAVAILABLE" in str(exc)
    )


def is_grounding_error(exc: Exception) -> bool:
    message = str(exc).lower()
    status = getattr(exc, "status_code", None)
    return status in (400, 403) and ("ground" in message or "google_search" in message or "search" in message)


async def generate_content(prompt: str, use_search: bool = True, model: str | None = None) -> Any:
    """Send one generation request; the SDK retries 503 once before model failover."""
    config_options: dict[str, Any] = {"temperature": 0.2, "max_output_tokens": 400}
    if use_search:
        config_options["tools"] = [types.Tool(google_search=types.GoogleSearch())]
    config = types.GenerateContentConfig(**config_options)
    return await asyncio.to_thread(
        client.models.generate_content,
        model=model or MODEL,
        contents=prompt,
        config=config,
    )


async def generate_recommendation(prompt: str) -> tuple[Any, str]:
    """Try configured Gemini, then a free-tier fallback if it is unavailable or limited."""
    attempts: list[tuple[str, bool]] = [(MODEL, USE_SEARCH)]
    if FALLBACK_MODEL != MODEL:
        attempts.append((FALLBACK_MODEL, False))
    last_error: Exception | None = None
    index = 0
    while index < len(attempts):
        model, use_search = attempts[index]
        try:
            response = await generate_content(prompt, use_search=use_search, model=model)
            if model != MODEL:
                logger.info("Recommendation generated with fallback model %s", model)
            return response, model
        except Exception as exc:
            last_error = exc
            can_fallback = (
                is_quota_error(exc)
                or is_temporary_unavailable_error(exc)
                or (use_search and is_grounding_error(exc))
            )
            if not can_fallback:
                raise
            if use_search and (is_quota_error(exc) or is_grounding_error(exc)):
                attempts.insert(index + 1, (model, False))
            logger.warning("Gemini model %s failed; trying the next available option", model)
        index += 1
    if last_error:
        raise last_error
    raise RuntimeError("No Gemini model attempts were configured")


async def recommend(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_chat or not update.message:
        return
    remember_incoming(update)
    chat_id = update.effective_chat.id
    # Freeze the task at the moment this command arrives so later messages cannot
    # change which task this delayed recommendation answers.
    history_snapshot = [dict(item) for item in HISTORY[chat_id]]
    if not history_snapshot:
        await tracked_reply(update, "Əvvəlcə layihəni və ya tapşırığını yaz, sonra /recommend seç.")
        return
    if client is None:
        await tracked_reply(update, "Bot konfiqurasiya edilməyib: .env faylına GEMINI_API_KEY əlavə et.")
        return
    await tracked_reply(
        update,
        "Bu tapşırıq üçün tövsiyə hazırlanır…",
        reply_to_message_id=update.message.message_id,
    )
    await context.bot.send_chat_action(chat_id=chat_id, action=ChatAction.TYPING)
    rankings, note = await asyncio.to_thread(fetch_arena_leaderboard)
    prompt = make_prompt(history_snapshot, rankings, note)
    try:
        response, used_model = await generate_recommendation(prompt)
        answer = response.text or "Cavab alınmadı. Zəhmət olmasa yenidən cəhd et."
        if used_model != MODEL:
            answer = f"ℹ️ {used_model} ehtiyat modeli istifadə olundu.\n\n" + answer
        # Include URLs from Gemini's grounded web-search results in the answer.
        sources: list[str] = []
        for candidate in response.candidates or []:
            metadata = getattr(candidate, "grounding_metadata", None)
            for chunk in getattr(metadata, "grounding_chunks", []) or []:
                web = getattr(chunk, "web", None)
                uri = getattr(web, "uri", None)
                title = getattr(web, "title", None) or uri
                if uri and uri not in sources:
                    sources.append(f"- {title}: {uri}")
        if sources:
            answer += "\n\nMənbələr (veb axtarışı):\n" + "\n".join(sources[:6])
        # Telegram message limit is 4096 characters.
        for start_at in range(0, len(answer), 4000):
            await tracked_reply(
                update,
                answer[start_at : start_at + 4000],
                reply_to_message_id=update.message.message_id,
                disable_web_page_preview=True,
            )
    except Exception as exc:
        logger.exception("Recommendation request failed")
        if is_quota_error(exc):
            await tracked_reply(
                update,
                "Gemini API limitinə çatılıb. Bir az sonra yenidən /recommend göndər, "
                "yaxud Google AI Studio-da bu layihənin Usage, Rate limits və Billing "
                "bölmələrini yoxla: https://aistudio.google.com/rate-limit",
                reply_to_message_id=update.message.message_id,
            )
        elif is_temporary_unavailable_error(exc):
            await tracked_reply(
                update,
                "Gemini modelləri hazırda cavab vermir. Bir az sonra /recommend əmrini yenidən göndər.",
                reply_to_message_id=update.message.message_id,
            )
        else:
            await tracked_reply(
                update,
                "Tövsiyəni hazırlamaq alınmadı. API açarını və internet bağlantısını yoxla.",
                reply_to_message_id=update.message.message_id,
            )


def main() -> None:
    token = os.getenv("TELEGRAM_BOT_TOKEN")
    if not token:
        raise SystemExit("TELEGRAM_BOT_TOKEN .env faylında təyin edilməyib.")
    async def post_init(application: Application) -> None:
        await application.bot.set_my_commands(
            [
                BotCommand("start", "Botu başladın"),
                BotCommand("recommend", "Qısa tövsiyə al"),
                BotCommand("reset", "Söhbət yaddaşını təmizlə"),
                BotCommand("clear", "Söhbət kontekstini təmizlə"),
            ]
        )

    application = Application.builder().token(token).post_init(post_init).build()
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("reset", reset))
    application.add_handler(CommandHandler("clear", clear_chat))
    recommend_command = re.compile(r"^/recommend(?:@[A-Za-z0-9_]+)?(?:\s|$)", re.IGNORECASE)
    application.add_handler(
        MessageHandler(filters.COMMAND & filters.Regex(recommend_command), recommend)
    )
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, collect_message))
    logger.info("Arena Advisor bot is starting")
    application.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
