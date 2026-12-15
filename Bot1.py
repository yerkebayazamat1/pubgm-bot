import asyncio
import os
import sqlite3
from aiohttp import web
from aiogram import Bot, Dispatcher, F, Router
from aiogram.filters import CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    Message,
    ReplyKeyboardMarkup,
)

BOT_TOKEN = "".join(os.getenv("BOT_TOKEN", "").split())

router = Router()


def init_db():
    with sqlite3.connect("team_bot.db") as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS profiles (
                tg_id INTEGER PRIMARY KEY,
                username TEXT,
                game_nick TEXT,
                rank_kd TEXT,
                mic TEXT,
                bio TEXT
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS swipes (
                from_id INTEGER,
                to_id INTEGER,
                action TEXT,
                PRIMARY KEY (from_id, to_id)
            )
        """)


class ProfileForm(StatesGroup):
    game_nick = State()
    rank_kd = State()
    mic = State()
    bio = State()


def main_menu():
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="🔍 Найти тиммейта")],
            [KeyboardButton(text="📝 Моя анкета")],
        ],
        resize_keyboard=True,
    )


@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext):
    await state.clear()
    await message.answer(
        "Привет! Это бот для поиска тиммейтов.\n"
        "Заполни короткую анкету и нажимай «Найти тиммейта».",
        reply_markup=main_menu(),
    )


@router.message(F.text == "📝 Моя анкета")
async def start_profile(message: Message, state: FSMContext):
    await state.set_state(ProfileForm.game_nick)
    await message.answer("1/4. Введи свой игровой ник (и ID, если хочешь):")


@router.message(ProfileForm.game_nick)
async def process_nick(message: Message, state: FSMContext):
    await state.update_data(game_nick=message.text.strip())
    await state.set_state(ProfileForm.rank_kd)
    await message.answer("2/4. Какой у тебя ранг и примерный КД? (Например: Ас, КД 3.2)")


@router.message(ProfileForm.rank_kd)
async def process_rank(message: Message, state: FSMContext):
    await state.update_data(rank_kd=message.text.strip())
    await state.set_state(ProfileForm.mic)
    await message.answer("3/4. Есть ли микрофон и во сколько обычно играешь?")


@router.message(ProfileForm.mic)
async def process_mic(message: Message, state: FSMContext):
    await state.update_data(mic=message.text.strip())
    await state.set_state(ProfileForm.bio)
    await message.answer("4/4. Кого ищешь? Напиши пару слов о себе и стиле игры:")


@router.message(ProfileForm.bio)
async def process_bio(message: Message, state: FSMContext):
    data = await state.get_data()
    username = f"@{message.from_user.username}" if message.from_user.username else "скрыт (пиши по ID)"

    with sqlite3.connect("team_bot.db") as conn:
        conn.execute(
            """
            INSERT OR REPLACE INTO profiles (tg_id, username, game_nick, rank_kd, mic, bio)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                message.from_user.id,
                username,
                data["game_nick"],
                data["rank_kd"],
                data["mic"],
                message.text.strip(),
            ),
        )

    await state.clear()
    await message.answer("Анкета сохранена! Теперь можно искать напарников.", reply_markup=main_menu())


async def show_next_profile(user_id: int, target_message: Message):
    with sqlite3.connect("team_bot.db") as conn:
        row = conn.execute(
            """
            SELECT tg_id, game_nick, rank_kd, mic, bio
            FROM profiles
            WHERE tg_id != ?
              AND tg_id NOT IN (SELECT to_id FROM swipes WHERE from_id = ?)
            LIMIT 1
            """,
            (user_id, user_id),
        ).fetchone()

    if not row:
        kb = InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text="🔄 Посмотреть пропущенных снова", callback_data="reset_skips")]
            ]
        )
        await target_message.answer(
            "Новых анкет пока нет. Загляни чуть позже или сбрось пропущенных.",
            reply_markup=kb,
        )
        return

    tg_id, nick, rank_kd, mic, bio = row
    text = (
        f"🎮 Игрок: {nick}\n"
        f"🏆 Ранг и КД: {rank_kd}\n"
        f"🎙 Микрофон / время: {mic}\n"
        f"💬 О себе: {bio}"
    )
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="👍 Позвать играть", callback_data=f"like:{tg_id}"),
                InlineKeyboardButton(text="👎 Дальше", callback_data=f"skip:{tg_id}"),
            ]
        ]
    )
    await target_message.answer(text, reply_markup=kb)


@router.message(F.text == "🔍 Найти тиммейта")
async def find_teammate(message: Message):
    with sqlite3.connect("team_bot.db") as conn:
        me = conn.execute("SELECT 1 FROM profiles WHERE tg_id = ?", (message.from_user.id,)).fetchone()

    if not me:
        await message.answer("Сначала заполни свою анкету через кнопку «📝 Моя анкета».")
        return

    await show_next_profile(message.from_user.id, message)


@router.callback_query(F.data.startswith(("like:", "skip:")))
async def handle_swipe(callback: CallbackQuery, bot: Bot):
    action, target_id_str = callback.data.split(":")
    target_id = int(target_id_str)
    from_id = callback.from_user.id

    with sqlite3.connect("team_bot.db") as conn:
        conn.execute(
            "INSERT OR REPLACE INTO swipes (from_id, to_id, action) VALUES (?, ?, ?)",
            (from_id, target_id, action),
        )
        sender = conn.execute(
            "SELECT username, game_nick, rank_kd FROM profiles WHERE tg_id = ?",
            (from_id,),
        ).fetchone()

    if action == "like" and sender:
        username, nick, rank_kd = sender
        try:
            await bot.send_message(
                target_id,
                f"🔥 Тебя зовёт играть {nick} ({rank_kd})!\n"
                f"Написать в Telegram: {username}",
            )
            await callback.answer("Приглашение отправлено!")
        except Exception:
            await callback.answer("Игрок временно недоступен.")
    else:
        await callback.answer()

    await callback.message.delete()
    await show_next_profile(from_id, callback.message)


@router.callback_query(F.data == "reset_skips")
async def reset_skips(callback: CallbackQuery):
    with sqlite3.connect("team_bot.db") as conn:
        conn.execute(
            "DELETE FROM swipes WHERE from_id = ? AND action = 'skip'",
            (callback.from_user.id,),
        )
    await callback.message.delete()
    await show_next_profile(callback.from_user.id, callback.message)


async def health_check(request):
    return web.Response(text="Bot is running!")


async def start_web_server():
    app = web.Application()
    app.router.add_get("/", health_check)
    runner = web.AppRunner(app)
    await runner.setup()
    port = int(os.getenv("PORT", 10000))
    site = web.TCPSite(runner, "0.0.0.0", port)
    await site.start()


async def main():
    if not BOT_TOKEN:
        raise ValueError("Не задан BOT_TOKEN в переменных окружения!")
    init_db()
    await start_web_server()
    bot = Bot(token=BOT_TOKEN)
    dp = Dispatcher()
    dp.include_router(router)
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
