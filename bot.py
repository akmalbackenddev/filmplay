# bot.py - TO'G'RILANGAN KOD
import os
import asyncio
import logging
from datetime import datetime, timezone, timedelta
from typing import List, Dict, Optional, Union
import aiosqlite
from aiogram import Bot, Dispatcher, Router, F
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton, InputMediaVideo
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

# Configuration
TOKEN = os.getenv("BOT_TOKEN")
DB_PATH = os.getenv("DB_PATH", "bot_data.db")
ADMIN_ID = int(os.getenv("ADMIN_ID"))

# Logging setup
logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO
)
logger = logging.getLogger(__name__)

# Initialize bot and dispatcher
bot = Bot(token=TOKEN)
storage = MemoryStorage()
dp = Dispatcher(storage=storage)
router = Router()
dp.include_router(router)

# States - TO'G'RILANGAN
class AdminStates(StatesGroup):
    add_admin = State()
    remove_admin = State()
    add_channel = State()
    remove_channel = State()
    broadcast = State()
    wait_for_serial_id = State()
    wait_for_part_video = State()
    remove_content = State()
    add_movie = State()
    add_serial = State()
    add_serial_description = State()

def get_utc_now():
    """Get current UTC time with timezone awareness"""
    return datetime.now(timezone.utc)

class DatabaseManager:
    def __init__(self, db_path: str):
        self.db_path = db_path
    
    async def init_db(self):
        """Initialize database tables with proper schema"""
        async with aiosqlite.connect(self.db_path) as db:
            # Users table
            await db.execute("""
                CREATE TABLE IF NOT EXISTS users (
                    user_id INTEGER PRIMARY KEY,
                    username TEXT,
                    first_name TEXT,
                    last_name TEXT,
                    joined_at TEXT,
                    last_active TEXT
                )
            """)
            
            # Channels table
            await db.execute("""
                CREATE TABLE IF NOT EXISTS channels (
                    chat_id INTEGER PRIMARY KEY,
                    title TEXT,
                    username TEXT,
                    added_at TEXT
                )
            """)
            
            # Admins table
            await db.execute("""
                CREATE TABLE IF NOT EXISTS admins (
                    user_id INTEGER PRIMARY KEY,
                    added_at TEXT
                )
            """)
            
            # Content table (for both movies and serials)
            await db.execute("""
                CREATE TABLE IF NOT EXISTS content (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    file_id TEXT,  -- NULL bo'lishi mumkin, seriallar uchun
                    title TEXT,
                    description TEXT,
                    content_type TEXT DEFAULT 'movie', -- 'movie' or 'serial'
                    added_by INTEGER,
                    added_at TEXT
                )
            """)
            
            # Serial parts table
            await db.execute("""
                CREATE TABLE IF NOT EXISTS serial_parts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    serial_id INTEGER,
                    part_number INTEGER,
                    file_id TEXT NOT NULL,
                    title TEXT,
                    added_by INTEGER,
                    added_at TEXT,
                    FOREIGN KEY (serial_id) REFERENCES content (id)
                )
            """)
            
            # Activity table for statistics
            await db.execute("""
                CREATE TABLE IF NOT EXISTS user_activity (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER,
                    action TEXT,
                    action_at TEXT
                )
            """)
            
            await db.commit()
            
            # Add main admin if not exists
            try:
                await db.execute(
                    "INSERT OR IGNORE INTO admins (user_id, added_at) VALUES (?, ?)",
                    (ADMIN_ID, get_utc_now().isoformat())
                )
                await db.commit()
            except Exception as e:
                logger.error(f"Error adding main admin: {e}")
    
    async def add_user(self, user) -> None:
        """Add or update user in database"""
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute("""
                INSERT OR REPLACE INTO users (user_id, username, first_name, last_name, joined_at, last_active)
                VALUES (?, ?, ?, ?, ?, ?)
            """, (
                user.id, user.username, user.first_name or "", 
                user.last_name or "", get_utc_now().isoformat(),
                get_utc_now().isoformat()
            ))
            await db.execute(
                "INSERT INTO user_activity (user_id, action, action_at) VALUES (?, ?, ?)",
                (user.id, "start", get_utc_now().isoformat())
            )
            await db.commit()
    
    async def update_user_activity(self, user_id: int) -> None:
        """Update user's last activity time"""
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                "UPDATE users SET last_active = ? WHERE user_id = ?",
                (get_utc_now().isoformat(), user_id)
            )
            await db.commit()
    
    async def is_admin(self, user_id: int) -> bool:
        """Check if user is admin"""
        async with aiosqlite.connect(self.db_path) as db:
            cursor = await db.execute("SELECT 1 FROM admins WHERE user_id = ?", (user_id,))
            return await cursor.fetchone() is not None
    
    async def get_channels(self) -> List[Dict]:
        """Get all channels"""
        async with aiosqlite.connect(self.db_path) as db:
            cursor = await db.execute("SELECT chat_id, title, username FROM channels")
            rows = await cursor.fetchall()
            return [{"chat_id": row[0], "title": row[1], "username": row[2]} for row in rows]
    
    async def add_channel(self, chat_id: int, title: str, username: str = "") -> None:
        """Add channel to database"""
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                "INSERT OR REPLACE INTO channels (chat_id, title, username, added_at) VALUES (?, ?, ?, ?)",
                (chat_id, title, username, get_utc_now().isoformat())
            )
            await db.commit()
    
    async def remove_channel(self, chat_id: int) -> bool:
        """Remove channel from database"""
        async with aiosqlite.connect(self.db_path) as db:
            cursor = await db.execute("DELETE FROM channels WHERE chat_id = ?", (chat_id,))
            await db.commit()
            return cursor.rowcount > 0
    
    async def get_admins(self) -> List[Dict]:
        """Get all admins"""
        async with aiosqlite.connect(self.db_path) as db:
            cursor = await db.execute("SELECT user_id, added_at FROM admins")
            rows = await cursor.fetchall()
            return [{"user_id": row[0], "added_at": row[1]} for row in rows]
    
    async def add_admin(self, user_id: int) -> bool:
        """Add admin to database"""
        async with aiosqlite.connect(self.db_path) as db:
            try:
                await db.execute(
                    "INSERT INTO admins (user_id, added_at) VALUES (?, ?)",
                    (user_id, get_utc_now().isoformat())
                )
                await db.commit()
                return True
            except Exception as e:
                logger.error(f"Error adding admin: {e}")
                return False
    
    async def remove_admin(self, user_id: int) -> bool:
        """Remove admin from database"""
        async with aiosqlite.connect(self.db_path) as db:
            cursor = await db.execute("DELETE FROM admins WHERE user_id = ?", (user_id,))
            await db.commit()
            return cursor.rowcount > 0
    
    # Content methods (for both movies and serials)
    async def add_content(self, file_id: str, title: str, description: str, content_type: str, added_by: int) -> int:
        """Add content to database and return its ID"""
        async with aiosqlite.connect(self.db_path) as db:
            try:
                cursor = await db.execute(
                    """INSERT INTO content (file_id, title, description, content_type, added_by, added_at)
                    VALUES (?, ?, ?, ?, ?, ?)""",
                    (file_id, title, description, content_type, added_by, get_utc_now().isoformat())
                )
                await db.commit()
                return cursor.lastrowid
            except Exception as e:
                logger.error(f"Error adding content: {e}")
                return 0
    
    async def get_content(self, content_id: int) -> Optional[Dict]:
        """Get content by ID"""
        async with aiosqlite.connect(self.db_path) as db:
            cursor = await db.execute(
                "SELECT id, file_id, title, description, content_type FROM content WHERE id = ?",
                (content_id,)
            )
            row = await cursor.fetchone()
            if row:
                return {
                    "id": row[0], 
                    "file_id": row[1], 
                    "title": row[2], 
                    "description": row[3],
                    "content_type": row[4]
                }
            return None
    
    async def delete_content(self, content_id: int) -> bool:
        """Delete content by ID"""
        async with aiosqlite.connect(self.db_path) as db:
            # First delete serial parts if any
            await db.execute("DELETE FROM serial_parts WHERE serial_id = ?", (content_id,))
            
            # Then delete the content
            cursor = await db.execute("DELETE FROM content WHERE id = ?", (content_id,))
            await db.commit()
            return cursor.rowcount > 0
    
    async def get_all_content(self, content_type: str = None) -> List[Dict]:
        """Get all content, optionally filtered by type"""
        async with aiosqlite.connect(self.db_path) as db:
            if content_type:
                cursor = await db.execute(
                    "SELECT id, title, description, content_type, added_at FROM content WHERE content_type = ? ORDER BY id",
                    (content_type,)
                )
            else:
                cursor = await db.execute(
                    "SELECT id, title, description, content_type, added_at FROM content ORDER BY id"
                )
            
            rows = await cursor.fetchall()
            return [{
                "id": row[0], 
                "title": row[1], 
                "description": row[2],
                "content_type": row[3],
                "added_at": row[4]
            } for row in rows]
    
    async def get_content_count(self, content_type: str = None) -> int:
        """Get total number of content, optionally filtered by type"""
        async with aiosqlite.connect(self.db_path) as db:
            if content_type:
                cursor = await db.execute("SELECT COUNT(*) FROM content WHERE content_type = ?", (content_type,))
            else:
                cursor = await db.execute("SELECT COUNT(*) FROM content")
            
            result = await cursor.fetchone()
            return result[0] if result else 0
    
    # Serial parts methods
    async def add_serial_part(self, serial_id: int, part_number: int, file_id: str, title: str, added_by: int) -> bool:
        """Add a part to a serial"""
        async with aiosqlite.connect(self.db_path) as db:
            try:
                await db.execute(
                    """INSERT INTO serial_parts (serial_id, part_number, file_id, title, added_by, added_at)
                    VALUES (?, ?, ?, ?, ?, ?)""",
                    (serial_id, part_number, file_id, title, added_by, get_utc_now().isoformat())
                )
                await db.commit()
                return True
            except Exception as e:
                logger.error(f"Error adding serial part: {e}")
                return False
    
    async def get_serial_parts(self, serial_id: int) -> List[Dict]:
        """Get all parts of a serial"""
        async with aiosqlite.connect(self.db_path) as db:
            cursor = await db.execute(
                "SELECT part_number, file_id, title FROM serial_parts WHERE serial_id = ? ORDER BY part_number",
                (serial_id,)
            )
            rows = await cursor.fetchall()
            return [{
                "part_number": row[0],
                "file_id": row[1],
                "title": row[2]
            } for row in rows]
    
    async def get_serial_part(self, serial_id: int, part_number: int) -> Optional[Dict]:
        """Get specific part of a serial"""
        async with aiosqlite.connect(self.db_path) as db:
            cursor = await db.execute(
                "SELECT part_number, file_id, title FROM serial_parts WHERE serial_id = ? AND part_number = ?",
                (serial_id, part_number)
            )
            row = await cursor.fetchone()
            if row:
                return {
                    "part_number": row[0],
                    "file_id": row[1],
                    "title": row[2]
                }
            return None
    
    async def get_serial_parts_count(self, serial_id: int) -> int:
        """Get number of parts in a serial"""
        async with aiosqlite.connect(self.db_path) as db:
            cursor = await db.execute("SELECT COUNT(*) FROM serial_parts WHERE serial_id = ?", (serial_id,))
            result = await cursor.fetchone()
            return result[0] if result else 0
    
    async def get_statistics(self) -> Dict:
        """Get comprehensive statistics"""
        async with aiosqlite.connect(self.db_path) as db:
            # Total users
            cursor = await db.execute("SELECT COUNT(*) FROM users")
            total_users = (await cursor.fetchone())[0]
            
            # Monthly users (last 30 days)
            monthly_date = (get_utc_now() - timedelta(days=30)).isoformat()
            cursor = await db.execute("SELECT COUNT(*) FROM users WHERE joined_at >= ?", (monthly_date,))
            monthly_users = (await cursor.fetchone())[0]
            
            # Weekly users (last 7 days)
            weekly_date = (get_utc_now() - timedelta(days=7)).isoformat()
            cursor = await db.execute("SELECT COUNT(*) FROM users WHERE joined_at >= ?", (weekly_date,))
            weekly_users = (await cursor.fetchone())[0]
            
            # Daily users (today)
            today = get_utc_now().date().isoformat()
            cursor = await db.execute("SELECT COUNT(*) FROM users WHERE DATE(joined_at) = ?", (today,))
            daily_users = (await cursor.fetchone())[0]
            
            # Active users (last 7 days)
            cursor = await db.execute("SELECT COUNT(*) FROM users WHERE last_active >= ?", (weekly_date,))
            active_users = (await cursor.fetchone())[0]
            
            # Content counts
            movies_count = await self.get_content_count('movie')
            serials_count = await self.get_content_count('serial')
            
            return {
                "total_users": total_users,
                "monthly_users": monthly_users,
                "weekly_users": weekly_users,
                "daily_users": daily_users,
                "active_users": active_users,
                "movies_count": movies_count,
                "serials_count": serials_count
            }
    
    async def get_all_users(self) -> List[int]:
        """Get all user IDs for broadcasting"""
        async with aiosqlite.connect(self.db_path) as db:
            cursor = await db.execute("SELECT user_id FROM users")
            rows = await cursor.fetchall()
            return [row[0] for row in rows]

# Initialize database manager
db = DatabaseManager(DB_PATH)

async def check_subscription(user_id: int) -> List[Dict]:
    """Check if user is subscribed to all channels"""
    channels = await db.get_channels()
    not_subscribed = []
    
    for channel in channels:
        try:
            member = await bot.get_chat_member(channel["chat_id"], user_id)
            if member.status in ("left", "kicked"):
                not_subscribed.append(channel)
        except Exception as e:
            logger.error(f"Error checking subscription: {e}")
            not_subscribed.append(channel)
    
    return not_subscribed

async def send_admin_notification(user: Dict, action: str = "start"):
    """Send notification to all admins when user starts bot"""
    admins = await db.get_admins()
    message = (
        f"👤 Yangi foydalanuvchi:\n"
        f"ID: {user.id}\n"
        f"Ism: {user.first_name or 'N/A'}\n"
        f"Username: @{user.username or 'N/A'}\n"
        f"Harakat: /{action}\n"
        f"Vaqt: {get_utc_now().strftime('%Y-%m-%d %H:%M:%S')}"
    )
    
    for admin in admins:
        try:
            await bot.send_message(admin["user_id"], message)
        except Exception as e:
            logger.error(f"Error sending admin notification: {e}")

# User handlers
@router.message(CommandStart())
async def start_handler(message: Message):
    """Handle /start command - faqat user panel ko'rsatiladi"""
    user = message.from_user
    await db.add_user(user)
    
    # Send notification to admins
    await send_admin_notification(user, "start")
    
    # Check subscription for non-admin users
    channels = await db.get_channels()
    if channels:
        not_subscribed = await check_subscription(user.id)
        if not_subscribed:
            keyboard = []
            for channel in not_subscribed:
                if channel.get("username"):
                    url = f"https://t.me/{channel['username']}"
                else:
                    try:
                        chat = await bot.get_chat(channel["chat_id"])
                        url = chat.invite_link if chat.invite_link else f"https://t.me/{chat.username}" if chat.username else f"https://t.me/c/{str(channel['chat_id']).replace('-100', '')}"
                    except:
                        url = f"https://t.me/{channel['chat_id']}"
                
                keyboard.append([InlineKeyboardButton(
                    text=f"📢 {channel['title']}", 
                    url=url
                )])
            
            keyboard.append([InlineKeyboardButton(text="✅ Tekshirish", callback_data="check_subscription")])
            
            await message.answer(
                "📺 Botdan foydalanish uchun quyidagi kanal(lar)ga obuna bo'lishingiz kerak:",
                reply_markup=InlineKeyboardMarkup(inline_keyboard=keyboard)
            )
            return
    
    # If subscribed or no channels required
    movies_count = await db.get_content_count('movie')
    serials_count = await db.get_content_count('serial')
    
    # Admin bo'lsa ham user panel ko'rsatiladi, /admin orqali admin panelga kiradi
    if await db.is_admin(user.id):
        await message.answer(
            f"🎬 Kino roomga Xush kelibsiz! \n"
            "Kino yoki serial ko'rish uchun uning kodini yuboring\n"

        )
    else:
        await message.answer(
            f"🎬 Kino roomga Xush kelibsiz! \n"
            "Kino yoki serial ko'rish uchun uning kodini yuboring\n"

        )

@router.message(Command("admin"))
async def admin_command_handler(message: Message):
    """Handle /admin command - admin panelga kirish"""
    user = message.from_user
    
    if not await db.is_admin(user.id):
        await message.answer("❌ Sizda admin huquqi yo'q.")
        return
    
    await show_admin_panel(message)

@router.callback_query(F.data == "check_subscription")
async def check_subscription_callback(callback: CallbackQuery):
    """Handle subscription check callback"""
    user = callback.from_user
    not_subscribed = await check_subscription(user.id)
    
    if not_subscribed:
        keyboard = []
        for channel in not_subscribed:
            if channel.get("username"):
                url = f"https://t.me/{channel['username']}"
            else:
                try:
                    chat = await bot.get_chat(channel["chat_id"])
                    url = chat.invite_link if chat.invite_link else f"https://t.me/{chat.username}" if chat.username else f"https://t.me/c/{str(channel['chat_id']).replace('-100', '')}"
                except:
                    url = f"https://t.me/{channel['chat_id']}"
            
            keyboard.append([InlineKeyboardButton(
                text=f"📢 {channel['title']}", 
                url=url
            )])
        
        keyboard.append([InlineKeyboardButton(text="✅ Tekshirish", callback_data="check_subscription")])
        
        await callback.message.edit_text(
            "❌ Hali barcha kanallarga obuna bo'lmagansiz:",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=keyboard)
        )
    else:
        movies_count = await db.get_content_count('movie')
        serials_count = await db.get_content_count('serial')
        
        # Admin bo'lsa ham user panel ko'rsatiladi
        if await db.is_admin(user.id):
            text = (f"✅ Tabriklaymiz! Barcha kanallarga obuna bo'ldingiz.\n\n"
                   f"📁 Jami kinolar: {movies_count} ta\n"
                   f"📺 Jami seriallar: {serials_count} ta\n\n"
                   "Endi kino yoki serial kodini yuborib tomosha qilishingiz mumkin.\n\n"
                   "💠 Admin panelga kirish uchun /admin buyrug'ini yuboring")
        else:
            text = (f"✅ Tabriklaymiz! Barcha kanallarga obuna bo'ldingiz.\n\n"
                   f"📁 Jami kinolar: {movies_count} ta\n"
                   f"📺 Jami seriallar: {serials_count} ta\n\n"
                   "Endi kino yoki serial kodini yuborib tomosha qilishingiz mumkin.")
        
        await callback.message.edit_text(text)

# Admin panel
async def show_admin_panel(message: Union[Message, CallbackQuery]):
    """Show admin panel"""
    movies_count = await db.get_content_count('movie')
    serials_count = await db.get_content_count('serial')
    
    keyboard = [
        [InlineKeyboardButton(text="👥 Adminlar", callback_data="admin_manage")],
        [InlineKeyboardButton(text="📺 Kanallar", callback_data="channel_manage")],
        [InlineKeyboardButton(text="📊 Statistika", callback_data="stats")],
        [InlineKeyboardButton(text=f"🎬 Kontent ({movies_count + serials_count})", callback_data="content_manage")],
        [InlineKeyboardButton(text="📢 Xabar Yuborish", callback_data="broadcast")]
    ]
    
    if isinstance(message, Message):
        await message.answer(
            "🛠 Admin Panelga xush kelibsiz:",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=keyboard)
        )
    else:
        await message.message.edit_text(
            "🛠 Admin Panel:",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=keyboard)
        )

@router.callback_query(F.data == "back_to_main")
async def back_to_main(callback: CallbackQuery):
    """Go back to main menu"""
    await show_admin_panel(callback)

@router.callback_query(F.data == "cancel_action")
async def cancel_action(callback: CallbackQuery, state: FSMContext):
    """Cancel current action and return to admin panel"""
    await state.clear()
    await show_admin_panel(callback)

# Admin management
@router.callback_query(F.data == "admin_manage")
async def admin_manage(callback: CallbackQuery):
    """Admin management menu"""
    admins = await db.get_admins()
    admin_list = "\n".join([f"• {admin['user_id']}" for admin in admins])
    
    keyboard = [
        [InlineKeyboardButton(text="➕ Admin Qo'shish", callback_data="add_admin")],
        [InlineKeyboardButton(text="➖ Admin O'chirish", callback_data="remove_admin")],
        [InlineKeyboardButton(text="🔙 Orqaga", callback_data="back_to_main")]
    ]
    
    await callback.message.edit_text(
        f"👥 Adminlar ({len(admins)} ta):\n\n{admin_list}",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=keyboard)
    )

@router.callback_query(F.data == "add_admin")
async def add_admin_handler(callback: CallbackQuery, state: FSMContext):
    """Start add admin conversation"""
    keyboard = [[InlineKeyboardButton(text="❌ Bekor qilish", callback_data="cancel_action")]]
    
    await callback.message.edit_text(
        "Yangi adminning user ID sini yuboring:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=keyboard)
    )
    await state.set_state(AdminStates.add_admin)

@router.message(AdminStates.add_admin)
async def add_admin_process(message: Message, state: FSMContext):
    """Process adding admin"""
    try:
        user_id = int(message.text)
        success = await db.add_admin(user_id)
        
        if success:
            await message.answer(f"✅ Admin qo'shildi: {user_id}")
        else:
            await message.answer("❌ Xatolik: Admin allaqachon mavjud yoki xato user ID")
    except ValueError:
        await message.answer("❌ Iltimos, faqat raqam yuboring")
    
    await state.clear()
    await show_admin_panel(message)

@router.callback_query(F.data == "remove_admin")
async def remove_admin_handler(callback: CallbackQuery, state: FSMContext):
    """Start remove admin conversation"""
    keyboard = [[InlineKeyboardButton(text="❌ Bekor qilish", callback_data="cancel_action")]]
    
    await callback.message.edit_text(
        "O'chirish uchun admin user ID sini yuboring:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=keyboard)
    )
    await state.set_state(AdminStates.remove_admin)

@router.message(AdminStates.remove_admin)
async def remove_admin_process(message: Message, state: FSMContext):
    """Process removing admin"""
    try:
        user_id = int(message.text)
        success = await db.remove_admin(user_id)
        
        if success:
            await message.answer(f"✅ Admin o'chirildi: {user_id}")
        else:
            await message.answer("❌ Xatolik: Admin topilmadi")
    except ValueError:
        await message.answer("❌ Iltimos, faqat raqam yuboring")
    
    await state.clear()
    await show_admin_panel(message)

# Channel management
@router.callback_query(F.data == "channel_manage")
async def channel_manage(callback: CallbackQuery):
    """Channel management menu"""
    channels = await db.get_channels()
    if channels:
        channel_list = "\n".join([f"• {channel['title']} (ID: {channel['chat_id']})" for channel in channels])
    else:
        channel_list = "Hech qanday kanal qo'shilmagan"
    
    keyboard = [
        [InlineKeyboardButton(text="➕ Kanal Qo'shish", callback_data="add_channel")],
        [InlineKeyboardButton(text="➖ Kanal O'chirish", callback_data="remove_channel")],
        [InlineKeyboardButton(text="🔙 Orqaga", callback_data="back_to_main")]
    ]
    
    await callback.message.edit_text(
        f"📺 Kanallar ({len(channels)} ta):\n\n{channel_list}",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=keyboard)
    )

@router.callback_query(F.data == "add_channel")
async def add_channel_handler(callback: CallbackQuery, state: FSMContext):
    """Start add channel conversation"""
    keyboard = [[InlineKeyboardButton(text="❌ Bekor qilish", callback_data="cancel_action")]]
    
    await callback.message.edit_text(
        "Kanalning @username yoki chat ID sini yuboring:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=keyboard)
    )
    await state.set_state(AdminStates.add_channel)

@router.message(AdminStates.add_channel)
async def add_channel_process(message: Message, state: FSMContext):
    """Process adding channel"""
    try:
        channel_identifier = message.text
        chat = await bot.get_chat(channel_identifier)
        
        await db.add_channel(chat.id, chat.title, chat.username)
        await message.answer(f"✅ Kanal qo'shildi: {chat.title}")
    except Exception as e:
        await message.answer(f"❌ Xatolik: {str(e)}")
    
    await state.clear()
    await show_admin_panel(message)

@router.callback_query(F.data == "remove_channel")
async def remove_channel_handler(callback: CallbackQuery, state: FSMContext):
    """Start remove channel conversation"""
    keyboard = [[InlineKeyboardButton(text="❌ Bekor qilish", callback_data="cancel_action")]]
    
    await callback.message.edit_text(
        "O'chirish uchun kanal chat ID sini yuboring:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=keyboard)
    )
    await state.set_state(AdminStates.remove_channel)

@router.message(AdminStates.remove_channel)
async def remove_channel_process(message: Message, state: FSMContext):
    """Process removing channel"""
    try:
        chat_id = int(message.text)
        success = await db.remove_channel(chat_id)
        
        if success:
            await message.answer(f"✅ Kanal o'chirildi: {chat_id}")
        else:
            await message.answer("❌ Xatolik: Kanal topilmadi")
    except ValueError:
        await message.answer("❌ Iltimos, faqat raqam yuboring")
    
    await state.clear()
    await show_admin_panel(message)

# Statistics
@router.callback_query(F.data == "stats")
async def show_stats(callback: CallbackQuery):
    """Show statistics"""
    stats = await db.get_statistics()
    
    message = (
        f"📊 Bot Statistikasi:\n\n"
        f"👥 Jami obunachilar: {stats['total_users']}\n"
        f"📈 Oylik obunachilar: {stats['monthly_users']}\n"
        f"📅 Haftalik obunachilar: {stats['weekly_users']}\n"
        f"📆 Kunlik obunachilar: {stats['daily_users']}\n"
        f"🔥 Faol obunachilar (haftalik): {stats['active_users']}\n"
        f"🎬 Jami kinolar: {stats['movies_count']}\n"
        f"📺 Jami seriallar: {stats['serials_count']}"
    )
    
    keyboard = [[InlineKeyboardButton(text="🔙 Orqaga", callback_data="back_to_main")]]
    await callback.message.edit_text(message, reply_markup=InlineKeyboardMarkup(inline_keyboard=keyboard))

# Content management
@router.callback_query(F.data == "content_manage")
async def content_manage(callback: CallbackQuery):
    """Content management menu"""
    movies_count = await db.get_content_count('movie')
    serials_count = await db.get_content_count('serial')
    total_count = movies_count + serials_count
    
    keyboard = [
        [InlineKeyboardButton(text="➕ Kino Qo'shish", callback_data="add_movie")],
        [InlineKeyboardButton(text="➕ Serial Qo'shish", callback_data="add_serial")],
        [InlineKeyboardButton(text="➖ Kontent O'chirish", callback_data="remove_content")],
        [InlineKeyboardButton(text="📋 Kinolar Ro'yxati", callback_data="movie_list")],
        [InlineKeyboardButton(text="📋 Seriallar Ro'yxati", callback_data="serial_list")],
        [InlineKeyboardButton(text="➕ Serialga Qism Qo'shish", callback_data="add_serial_part")],
        [InlineKeyboardButton(text="🔙 Orqaga", callback_data="back_to_main")]
    ]
    
    await callback.message.edit_text(
        f"🎬 Kontent boshqaruvi:\n\nJami: {total_count} ta\nKinolar: {movies_count} ta\nSeriallar: {serials_count} ta",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=keyboard)
    )

# Kino qo'shish
@router.callback_query(F.data == "add_movie")
async def add_movie_handler(callback: CallbackQuery, state: FSMContext):
    """Start add movie"""
    keyboard = [[InlineKeyboardButton(text="❌ Bekor qilish", callback_data="cancel_action")]]
    
    await callback.message.edit_text(
        "🎬 Kino qo'shish uchun video yuboring.\n\n"
        "Video caption sifatida kino nomi va tavsifini yuboring:\n"
        "Misol: Interstellar - Fantasik film",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=keyboard)
    )
    await state.set_state(AdminStates.add_movie)

# Serial qo'shish - TO'G'RILANDI
@router.callback_query(F.data == "add_serial")
async def add_serial_handler(callback: CallbackQuery, state: FSMContext):
    """Start add serial - faqat nom va tavsif"""
    keyboard = [[InlineKeyboardButton(text="❌ Bekor qilish", callback_data="cancel_action")]]
    
    await callback.message.edit_text(
        "📺 Serial qo'shish uchun SERIAL NOMINI yuboring:\n"
        "Misol: Breaking Bad",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=keyboard)
    )
    await state.set_state(AdminStates.add_serial)

@router.message(AdminStates.add_serial)
async def process_serial_name(message: Message, state: FSMContext):
    """Process serial name and ask for description"""
    if not message.text:
        await message.answer("❌ Iltimos, serial nomini matn shaklida yuboring.")
        return
        
    serial_title = message.text.strip()
    await state.update_data(serial_title=serial_title)
    
    keyboard = [[InlineKeyboardButton(text="❌ Bekor qilish", callback_data="cancel_action")]]
    
    await message.answer(
        f"📝 Endi '{serial_title}' seriali uchun tavsif yuboring:\n"
        "Misol: Jinoyat dramasi",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=keyboard)
    )
    await state.set_state(AdminStates.add_serial_description)

@router.message(AdminStates.add_serial_description)
async def process_serial_description(message: Message, state: FSMContext):
    """Process serial description and save serial (NO VIDEO)"""
    if not message.text:
        await message.answer("❌ Iltimos, serial tavsifini matn shaklida yuboring.")
        return
        
    serial_description = message.text.strip()
    data = await state.get_data()
    serial_title = data['serial_title']
    
    # ✅ Serialni bazaga file_id SIZ qo'shamiz
    serial_id = await db.add_content(
        None,  # file_id None bo'ladi
        serial_title,
        serial_description,
        "serial",
        message.from_user.id
    )
    
    if serial_id:
        await message.answer(
            f"✅ Serial muvaffaqiyatli qo'shildi!\n\n"
            f"📺 ID: {serial_id}\n"
            f"📹 Nomi: {serial_title}\n"
            f"📝 Tavsif: {serial_description}\n\n"
            f"Endi 'Serialga qism qo'shish' orqali serialga qismlar qo'shishingiz mumkin."
        )
        
        # Send notification to all admins
        admins = await db.get_admins()
        user = message.from_user
        for admin in admins:
            if admin["user_id"] != user.id:
                try:
                    await bot.send_message(
                        admin["user_id"],
                        f"📺 Yangi serial qo'shildi!\nID: {serial_id}\nNomi: {serial_title}\nQo'shgan: {user.first_name} (@{user.username or 'N/A'})"
                    )
                except Exception as e:
                    logger.error(f"Error sending content notification: {e}")
    else:
        await message.answer("❌ Xatolik: Serial saqlanmadi.")
    
    await state.clear()
    await show_admin_panel(message)

# Video qabul qilish
@router.message(AdminStates.add_movie, F.video)
async def handle_movie_upload(message: Message, state: FSMContext):
    """Handle movie upload from admins"""
    await process_content_upload(message, state, "movie")

async def process_content_upload(message: Message, state: FSMContext, content_type: str):
    """Process content upload"""
    user = message.from_user
    
    if not await db.is_admin(user.id):
        await message.answer("❌ Faqat adminlar video yuklashi mumkin.")
        return
    
    video = message.video
    caption = message.caption or ""
    
    content_type_text = "kino" if content_type == "movie" else "serial"
    
    # Extract title and description from caption
    if " - " in caption:
        title, description = caption.split(" - ", 1)
        title = title.strip()
        description = description.strip()
    else:
        title = caption.strip() or f"{content_type_text.capitalize()} #{await db.get_content_count(content_type) + 1}"
        description = ""
    
    content_id = await db.add_content(
        video.file_id, 
        title, 
        description, 
        content_type, 
        user.id
    )
    
    if content_id:
        await message.answer(
            f"✅ {content_type_text.capitalize()} muvaffaqiyatli yuklandi!\n\n"
            f"🎬 ID: {content_id}\n"
            f"📹 Nomi: {title}\n"
            f"{f'📝 Tavsif: {description}' if description else ''}\n\n"
            f"Endi foydalanuvchilar '{content_id}' raqamini yuborib tomosha qilishi mumkin."
        )
        
        # Send notification to all admins
        admins = await db.get_admins()
        for admin in admins:
            if admin["user_id"] != user.id:
                try:
                    await bot.send_message(
                        admin["user_id"],
                        f"🎬 Yangi {content_type_text} yuklandi!\nID: {content_id}\nNomi: {title}\nYuklovchi: {user.first_name} (@{user.username or 'N/A'})"
                    )
                except Exception as e:
                    logger.error(f"Error sending content notification: {e}")
    else:
        await message.answer("❌ Xatolik: Kontent saqlanmadi.")
    
    await state.clear()
    await show_admin_panel(message)

@router.callback_query(F.data == "remove_content")
async def remove_content_handler(callback: CallbackQuery, state: FSMContext):
    """Start remove content conversation"""
    keyboard = [[InlineKeyboardButton(text="❌ Bekor qilish", callback_data="cancel_action")]]
    
    await callback.message.edit_text(
        "O'chirish uchun kino/serial kodini yuboring:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=keyboard)
    )
    await state.set_state(AdminStates.remove_content)

@router.message(AdminStates.remove_content)
async def remove_content_process(message: Message, state: FSMContext):
    """Process removing content"""
    try:
        content_id = int(message.text)
        content = await db.get_content(content_id)
        
        if content:
            success = await db.delete_content(content_id)
            if success:
                content_type = "kino" if content['content_type'] == 'movie' else "serial"
                await message.answer(f"✅ {content_type.capitalize()} o'chirildi: {content_id} - {content['title']}")
            else:
                await message.answer("❌ Xatolik: Kontent o'chirilmadi")
        else:
            await message.answer("❌ Xatolik: Bunday kod da kontent topilmadi")
    except ValueError:
        await message.answer("❌ Iltimos, faqat raqam yuboring")
    
    await state.clear()
    await show_admin_panel(message)

@router.callback_query(F.data == "movie_list")
async def movie_list(callback: CallbackQuery):
    """Show movie list"""
    movies = await db.get_all_content('movie')
    
    if not movies:
        await callback.message.edit_text(
            "📭 Hali hech qanday kino qo'shilmagan.",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🔙 Orqaga", callback_data="content_manage")]])
        )
        return
    
    movie_list_text = "📋 Kinolar ro'yxati:\n\n"
    for movie in movies:
        movie_list_text += f"🎬 {movie['id']}. {movie['title']}\n"
        if movie['description']:
            movie_list_text += f"   📝 {movie['description']}\n"
        movie_list_text += "\n"
    
    keyboard = [[InlineKeyboardButton(text="🔙 Orqaga", callback_data="content_manage")]]
    await callback.message.edit_text(movie_list_text, reply_markup=InlineKeyboardMarkup(inline_keyboard=keyboard))

@router.callback_query(F.data == "serial_list")
async def serial_list(callback: CallbackQuery):
    """Show serial list"""
    serials = await db.get_all_content('serial')
    
    if not serials:
        await callback.message.edit_text(
            "📭 Hali hech qanday serial qo'shilmagan.",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🔙 Orqaga", callback_data="content_manage")]])
        )
        return
    
    serial_list_text = "📋 Seriallar ro'yxati:\n\n"
    for serial in serials:
        parts_count = await db.get_serial_parts_count(serial['id'])
        serial_list_text += f"📺 {serial['id']}. {serial['title']} ({parts_count} qism)\n"
        if serial['description']:
            serial_list_text += f"   📝 {serial['description']}\n"
        serial_list_text += "\n"
    
    keyboard = [[InlineKeyboardButton(text="🔙 Orqaga", callback_data="content_manage")]]
    await callback.message.edit_text(serial_list_text, reply_markup=InlineKeyboardMarkup(inline_keyboard=keyboard))

# Serial parts management
@router.callback_query(F.data == "add_serial_part")
async def add_serial_part_handler(callback: CallbackQuery, state: FSMContext):
    """Start add serial part conversation"""
    keyboard = [[InlineKeyboardButton(text="❌ Bekor qilish", callback_data="cancel_action")]]
    
    await callback.message.edit_text(
        "Qism qo'shish uchun serial kodini yuboring:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=keyboard)
    )
    await state.set_state(AdminStates.wait_for_serial_id)

@router.message(AdminStates.wait_for_serial_id)
async def process_serial_id(message: Message, state: FSMContext):
    """Process serial ID for adding part"""
    try:
        serial_id = int(message.text)
        serial = await db.get_content(serial_id)
        
        if not serial or serial['content_type'] != 'serial':
            await message.answer("❌ Bunday kod da serial topilmadi")
            return
        
        parts_count = await db.get_serial_parts_count(serial_id)
        next_part = parts_count + 1
        
        await state.update_data(serial_id=serial_id, next_part=next_part)
        
        keyboard = [[InlineKeyboardButton(text="❌ Bekor qilish", callback_data="cancel_action")]]
        
        await message.answer(
            f"📺 Serial: {serial['title']}\n"
            f"🔢 Keyingi qism: {next_part}\n\n"
            f"Endi {next_part}-qism video faylini yuboring\n\n"
            "Video caption sifatida qism nomini yuboring (ixtiyoriy):\n"
            "Misol: Yangi sarguzasht",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=keyboard)
        )
        await state.set_state(AdminStates.wait_for_part_video)
        
    except ValueError:
        await message.answer("❌ Iltimos, faqat raqam yuboring")

@router.message(AdminStates.wait_for_part_video, F.video)
async def process_part_video(message: Message, state: FSMContext):
    """Process serial part video"""
    data = await state.get_data()
    video = message.video
    title = message.caption or f"{data['next_part']}-qism"
    
    success = await db.add_serial_part(
        data['serial_id'], 
        data['next_part'], 
        video.file_id, 
        title, 
        message.from_user.id
    )
    
    if success:
        await message.answer(
            f"✅ Serial qismi muvaffaqiyatli yuklandi!\n\n"
            f"📺 Serial ID: {data['serial_id']}\n"
            f"🔢 Qism: {data['next_part']}\n"
            f"📹 Nomi: {title}"
        )
    else:
        await message.answer("❌ Xatolik: Serial qismi saqlanmadi.")
    
    await state.clear()
    await show_admin_panel(message)

# Broadcast
@router.callback_query(F.data == "broadcast")
async def broadcast_handler(callback: CallbackQuery, state: FSMContext):
    """Start broadcast conversation"""
    keyboard = [[InlineKeyboardButton(text="❌ Bekor qilish", callback_data="cancel_action")]]
    
    await callback.message.edit_text(
        "Barcha foydalanuvchilarga yubormoqchi bo'lgan xabaringizni yuboring:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=keyboard)
    )
    await state.set_state(AdminStates.broadcast)

@router.message(AdminStates.broadcast)
async def broadcast_process(message: Message, state: FSMContext):
    """Process broadcast message"""
    broadcast_text = message.text
    users = await db.get_all_users()
    
    sent = 0
    failed = 0
    
    await message.answer(f"📢 Xabar {len(users)} ta foydalanuvchiga yuborilmoqda...")
    
    for user_id in users:
        try:
            await bot.send_message(user_id, broadcast_text)
            sent += 1
            await asyncio.sleep(0.1)  # Rate limiting
        except Exception as e:
            failed += 1
            logger.error(f"Error sending broadcast to {user_id}: {e}")
    
    await message.answer(
        f"📊 Xabar yuborish yakunlandi:\n\n"
        f"✅ Muvaffaqiyatli: {sent}\n"
        f"❌ Xatolik: {failed}\n"
        f"👥 Jami: {len(users)}"
    )
    
    await state.clear()
    await show_admin_panel(message)

# Content viewing for users
@router.message(F.text & ~F.text.startswith('/'))
async def handle_content_request(message: Message):
    """Handle content requests from users"""
    user = message.from_user
    text = message.text.strip()
    
    await db.update_user_activity(user.id)
    
    # Check subscription for non-admin users
    if not await db.is_admin(user.id):
        channels = await db.get_channels()
        if channels:
            not_subscribed = await check_subscription(user.id)
            if not_subscribed:
                await message.answer("❌ Botdan foydalanish uchun kanallarga obuna bo'lishingiz kerak. /start ni bosing")
                return
    
    try:
        content_id = int(text)
        content = await db.get_content(content_id)
        
        if content:
            if content['content_type'] == 'movie':
                # Movie - just send the video
                try:
                    caption = f"🎬 {content['title']}\n🔗 ID: {content['id']}"
                    if content['description']:
                        caption += f"\n📝 {content['description']}"
                    
                    await message.answer_video(
                        video=content["file_id"],
                        caption=caption
                    )
                except Exception as e:
                    await message.answer("❌ Xatolik: Kino yuklab bo'lmadi")
            
            else:  # Serial
                # For serials, send first part with navigation
                parts = await db.get_serial_parts(content['id'])
                if parts:
                    current_part = parts[0]  # First part
                    
                    caption = f"📺 {content['title']} - {current_part['title']}\n🔗 ID: {content['id']}\n🔢 Qism: 1/{len(parts)}"
                    if content['description']:
                        caption += f"\n📝 {content['description']}"
                    
                    # Create navigation keyboard
                    keyboard = []
                    if len(parts) > 1:
                        keyboard.append([InlineKeyboardButton(text="➡️ Keyingi qism", callback_data=f"serial_{content['id']}_2")])
                    
                    await message.answer_video(
                        video=current_part["file_id"],
                        caption=caption,
                        reply_markup=InlineKeyboardMarkup(inline_keyboard=keyboard) if keyboard else None
                    )
                else:
                    await message.answer("❌ Bu serialda hali hech qanday qism mavjud emas")
        else:
            await message.answer(f"❌ {content_id} kod li kontent topilmadi.")
    
    except ValueError:
        await message.answer("❌ Iltimos, faqat raqam yuboring (masalan: 1, 2, 3...)")

# Serial navigation
@router.callback_query(F.data.startswith("serial_"))
async def handle_serial_navigation(callback: CallbackQuery):
    """Handle serial part navigation"""
    data = callback.data.split("_")
    serial_id = int(data[1])
    part_number = int(data[2])
    
    content = await db.get_content(serial_id)
    if not content or content['content_type'] != 'serial':
        await callback.answer("❌ Serial topilmadi")
        return
    
    parts = await db.get_serial_parts(serial_id)
    if not parts or part_number < 1 or part_number > len(parts):
        await callback.answer("❌ Qism topilmadi")
        return
    
    current_part = parts[part_number - 1]
    
    caption = f"📺 {content['title']} - {current_part['title']}\n🔗 ID: {serial_id}\n🔢 Qism: {part_number}/{len(parts)}"
    if content['description']:
        caption += f"\n📝 {content['description']}"
    
    # Create navigation keyboard
    keyboard = []
    if part_number > 1:
        keyboard.append([InlineKeyboardButton(text="⬅️ Oldingi qism", callback_data=f"serial_{serial_id}_{part_number-1}")])
    if part_number < len(parts):
        if keyboard:
            keyboard[0].append(InlineKeyboardButton(text="➡️ Keyingi qism", callback_data=f"serial_{serial_id}_{part_number+1}"))
        else:
            keyboard.append([InlineKeyboardButton(text="➡️ Keyingi qism", callback_data=f"serial_{serial_id}_{part_number+1}")])
    
    try:
        await callback.message.edit_media(
            media=InputMediaVideo(
                media=current_part["file_id"],
                caption=caption
            ),
            reply_markup=InlineKeyboardMarkup(inline_keyboard=keyboard) if keyboard else None
        )
        await callback.answer()
    except Exception as e:
        await callback.answer("❌ Xatolik: Video yuklab bo'lmadi")

# Main function
async def main():
    """Main function"""
    # Initialize database
    await db.init_db()
    
    # Start bot
    logger.info("Bot ishga tushdi...")
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())