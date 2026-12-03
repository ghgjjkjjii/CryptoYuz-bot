
import os
import re
import uuid
import asyncio
import html
import requests
import feedparser

from bs4 import BeautifulSoup
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import (
    Application, CommandHandler, CallbackQueryHandler, ContextTypes
)

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
CHANNEL = os.getenv("CHANNEL_USERNAME", "@CryptoYuz")
ADMIN_ID = os.getenv("ADMIN_USER_ID")
OPENAI_KEY = os.getenv("OPENAI_API_KEY")
RSS_URL = "https://cointelegraph.com/rss"

pending = {}
seen = set()


def get_image(entry):
    for item in entry.get("media_content", []):
        if item.get("url"):
            return item["url"]

    for item in entry.get("media_thumbnail", []):
        if item.get("url"):
            return item["url"]

    for item in entry.get("enclosures", []):
        if item.get("href") and "image" in item.get("type", ""):
            return item["href"]

    link = entry.get("link", "")
    try:
        page = requests.get(link, timeout=15, headers={
            "User-Agent": "Mozilla/5.0"
        })
        soup = BeautifulSoup(page.text, "html.parser")
        tag = soup.find("meta", property="og:image")
        if tag:
            return tag.get("content")
    except Exception:
        pass

    return None


def rewrite_news(title, summary, link):
    prompt = f"""
این خبر را به فارسی روان و حرفه‌ای بازنویسی کن.
عنوان جذاب و متن دقیق و بی‌طرف باشد.
اطلاعات و اعداد خبر را تغییر نده.
از اضافه کردن تحلیل یا اطلاعات ساختگی خودداری کن.
عنوان و متن را کوتاه و مناسب کانال تلگرام بنویس.

عنوان: {title}
متن خبر: {summary}
"""

    response = requests.post(
        "https://api.openai.com/v1/chat/completions",
        headers={
            "Authorization": f"Bearer {OPENAI_KEY}",
            "Content-Type": "application/json"
        },
        json={
            "model": "gpt-4o-mini",
            "messages": [
                {"role": "user", "content": prompt}
            ],
            "temperature": 0.4
        },
        timeout=60
    )
    response.raise_for_status()
    return response.json()["choices"][0]["message"]["content"].strip()


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    await update.message.reply_text(
        f"ربات CryptoYuz فعال است.\nشناسه عددی شما:\n{user_id}\n\n"
        "این شناسه را برای تنظیمات Railway نگه دارید."
    )


async def get_id(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        f"شناسه عددی شما: {update.effective_user.id}"
    )


async def publish_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    if not ADMIN_ID or str(query.from_user.id) != ADMIN_ID:
        await query.message.reply_text("شما اجازه این عملیات را ندارید.")
        return

    action, item_id = query.data.split(":", 1)
    item = pending.pop(item_id, None)

    if not item:
        await query.message.reply_text("این خبر دیگر در صف تأیید نیست.")
        return

    if action == "publish":
        try:
            if item["image"]:
                await context.bot.send_photo(
                    chat_id=CHANNEL,
                    photo=item["image"],
                    caption=item["text"],
                    parse_mode="HTML"
                )
            else:
                await context.bot.send_message(
                    chat_id=CHANNEL,
                    text=item["text"],
                    parse_mode="HTML"
                )

            await query.edit_message_caption(
                caption="خبر با موفقیت در کانال منتشر شد."
            ) if query.message.photo else await query.edit_message_text(
                "خبر با موفقیت در کانال منتشر شد."
            )

        except Exception as error:
            await query.message.reply_text(
                f"خطا در انتشار خبر: {error}"
            )

    else:
        await query.edit_message_caption(
            caption="این خبر رد شد."
        ) if query.message.photo else await query.edit_message_text(
            "این خبر رد شد."
        )


async def check_news(app):
    while True:
        try:
            feed = await asyncio.to_thread(feedparser.parse, RSS_URL)

            for entry in feed.entries[:10]:
                link = entry.get("link", "")
                if not link or link in seen:
                    continue

                seen.add(link)

                if not OPENAI_KEY:
                    print("OPENAI_API_KEY تنظیم نشده است.")
                    continue

                title = entry.get("title", "خبر جدید")
                raw_summary = entry.get("summary", "")
                summary = BeautifulSoup(
                    raw_summary, "html.parser"
                ).get_text(" ", strip=True)

                image_url = await asyncio.to_thread(get_image, entry)

                try:
                    rewritten = await asyncio.to_thread(
                        rewrite_news, title, summary, link
                    )
                except Exception as error:
                    print("خطا در بازنویسی:", error)
                    continue

                parts = rewritten.split("\n", 1)
                clean_text = "\n".join(
                    html.escape(part.strip())
                    for part in parts if part.strip()
                )

                message = (
                    f"{clean_text}\n\n"
                    f'منبع: <a href="{html.escape(link, quote=True)}">'
                    f"Cointelegraph</a>\n\n"
                    f"<b>@CryptoYuz</b>"
                )

                item_id = uuid.uuid4().hex[:12]
                pending[item_id] = {
                    "text": message,
                    "image": image_url
                }

                keyboard = InlineKeyboardMarkup([[
                    InlineKeyboardButton(
                        "انتشار خبر", callback_data=f"publish:{item_id}"
                    ),
                    InlineKeyboardButton(
                        "رد خبر", callback_data=f"reject:{item_id}"
                    )
                ]])

                admin = os.getenv("ADMIN_USER_ID")
                if admin:
                    if image_url:
                        await app.bot.send_photo(
                            chat_id=int(admin),
                            photo=image_url,
                            caption=message[:1024],
                            parse_mode="HTML",
                            reply_markup=keyboard
                        )
                    else:
                        await app.bot.send_message(
                            chat_id=int(admin),
                            text=message,
                            parse_mode="HTML",
                            reply_markup=keyboard
                        )

        except Exception as error:
            print("خطای دریافت اخبار:", error)

        await asyncio.sleep(600)


async def post_init(app):
    app.news_task = asyncio.create_task(check_news(app))


async def post_shutdown(app):
    app.news_task.cancel()


def main():
    if not TOKEN:
        raise RuntimeError("TELEGRAM_BOT_TOKEN تنظیم نشده است.")

    app = (
        Application.builder()
        .token(TOKEN)
        .post_init(post_init)
        .post_shutdown(post_shutdown)
        .build()
    )

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("id", get_id))
    app.add_handler(CallbackQueryHandler(publish_callback))

    print("CryptoYuz Bot is running...")
    app.run_polling()


if __name__ == "__main__":
    main()
