import os
import json
import asyncio
import random
import glob
import re
from datetime import date
from telethon import TelegramClient, functions, events
from telethon.errors import (
    SessionPasswordNeededError, RPCError, UserNotMutualContactError, 
    InviteHashExpiredError, ChannelInvalidError, UsernameOccupiedError,
    FloodWaitError
)
from telethon.tl.types import Channel
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import (
    ApplicationBuilder, CommandHandler, CallbackQueryHandler,
    MessageHandler, ContextTypes, filters, Application
)

# === ملف البيانات ===
DATA_FILE = "data.json"
PROFILE_DIR = "profile_data"
PHOTOS_DIR = os.path.join(PROFILE_DIR, "photos")
NAMES_FILE = os.path.join(PROFILE_DIR, "names.txt")
BIOS_FILE = os.path.join(PROFILE_DIR, "bios.txt")

# انشئ مجلدات الملفات إن لم تكن موجودة
os.makedirs(PHOTOS_DIR, exist_ok=True)
for fpath in [NAMES_FILE, BIOS_FILE]:
    if not os.path.exists(fpath):
        with open(fpath, "w", encoding="utf-8") as _f:
            _f.write("")

# دالة تحديث/تحميل البيانات
def load_data():
    if os.path.exists(DATA_FILE):
        with open(DATA_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            # التأكد من وجود المفاتيح وتحديثها
            data.setdefault("tech_services", {})
            data["tech_services"].setdefault("username_to_squat", None)
            data["tech_services"].setdefault("squatting_delay", 60)
            data["tech_services"].setdefault("squatting_auto", False)
            
            data["tech_services"].setdefault("group_creation", {
                "count": 50, 
                "messages_count": 18,
                "bot_username": None,
                "output_channel": None,
                "group_names": ["مجموعة إعلانية جديدة", "قناة ترويج", "منصة دعائية"], 
                "is_running": False
            })
            data.setdefault("created_groups_today", 0)
            data.setdefault("last_creation_day", str(date.today()))
            # العداد الكلي
            data.setdefault("total_groups_created", 0)

            # إعدادات الهوية والنشر الأساسية
            data.setdefault("messages", [])
            data.setdefault("delay", 300)
            data.setdefault("groups", [])
            data.setdefault("identities", [])
            data.setdefault("current_identity", 0)
            data.setdefault("identity_delay", 3600)
            data.setdefault("identity_auto", False)
            data.setdefault("auto_posting", False)
            
            # معلومات تسجيل الدخول
            data.setdefault("api_id", None)
            data.setdefault("api_hash", None)
            data.setdefault("phone", None)
            data.setdefault("password", None)

            return data
    return {
        "api_id": None, "api_hash": None, "phone": None, "password": None,
        "messages": [], "delay": 300, "groups": [], "identities": [],
        "current_identity": 0, "identity_delay": 3600, "identity_auto": False,
        "auto_posting": False,
        "tech_services": {
            "username_to_squat": None, "squatting_delay": 60, "squatting_auto": False,
            "group_creation": {
                "count": 50, "messages_count": 18, "bot_username": None,
                "output_channel": None, "group_names": ["مجموعة إعلانية جديدة", "قناة ترويج", "منصة دعائية"], 
                "is_running": False
            }
        },
        "created_groups_today": 0,
        "last_creation_day": str(date.today()),
        "total_groups_created": 0 
    }

def save_data(data):
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

data = load_data()

# === إعدادات البوت ===
# ⚠️ ضع هنا رمز البوت الخاص بك و ID المالك
BOT_TOKEN = "8227887754:AAH8DIZCiGX2mu8FN0DB008MXgTMytfPV3I"
OWNER_ID = 7630494464 
SESSION_NAME = "my_account"

# حالات انتظار الإدخال
waiting_for = None
login_user_id = None
pending_identity = {}

# Telethon client state
client = None
is_logged_in = False

# مهام خلفية
auto_task = None
identity_auto_task = None
squatting_auto_task = None 
group_creation_task = None

# التحديد البرمجي لاسم الحدث الأنسب لطلبات الانضمام (لإصلاح المشكلات القديمة/الجديدة في Telethon)
JOIN_REQUEST_EVENT = getattr(events, 'ChatJoinRequest', events.ChatAction)

# === تهيئة Telethon client عند الحاجة (الكود المُصلح) ===
async def init_client():
    global client, is_logged_in
    if data.get("api_id") and data.get("api_hash"):
        if client and client.is_connected():
            try:
                await client.disconnect()
            except Exception:
                pass

        try:
            # FIX: تم حذف 'loop=loop' للسماح لـ Telethon بإدارة حلقة الأحداث تلقائيًا، مما يحل التعارض مع مكتبة البوت
            client = TelegramClient(SESSION_NAME, data["api_id"], data["api_hash"])
            
            await client.connect()
            
            if await client.is_user_authorized():
                is_logged_in = True
                print("✅ Telethon client authorized and ready.")
            else:
                is_logged_in = False
                print("⚠️ Telethon client connected but not authorized. Use /start -> Login.")
                
        except Exception as e:
            print(f"Error during client initialization/connection: {e}")
            client = None
            is_logged_in = False
    else:
        print("API ID or HASH missing. Telethon client cannot be initialized.")
        client = None
        is_logged_in = False

# === دالة تحقق المالك ===
async def is_owner(update: Update):
    user_id = update.effective_user.id if update.effective_user else None
    if user_id != OWNER_ID:
        if update.message:
            await update.message.reply_text("🚫 ليس لديك صلاحية استخدام هذا البوت!")
        elif update.callback_query:
            await update.callback_query.answer("🚫 لا تملك صلاحية التحكم!", show_alert=True)
        return False
    return True

# === إعداد مستمع طلبات الانضمام (يجب استدعاؤها بعد تسجيل الدخول) ===
async def setup_join_request_listener(client, application):
    @client.on(JOIN_REQUEST_EVENT) 
    async def handler_join_request(event):
        try:
            is_join_request = getattr(event, 'pending_join', False) or getattr(event, 'join_request', False)
            
            if is_join_request and event.user:
                chat_id = event.chat_id
                user_id = event.user_id
                
                print(f"💰 طلب انضمام جديد من المستخدم {user_id} إلى المجموعة {chat_id}")

                try:
                    await client(functions.messages.HideChatJoinRequestRequest(
                        peer=chat_id,
                        user_id=user_id,
                        approved=True
                    ))
                    
                    await application.bot.send_message(
                        OWNER_ID, 
                        f"✅ **تم قبول طلب الانضمام الفوري**:\n"
                        f"• المستخدم: `{user_id}`\n"
                        f"• المجموعة: `{chat_id}`",
                        parse_mode="Markdown"
                    )

                except Exception as e:
                    print(f"❌ فشل قبول طلب الانضمام لـ {user_id}: {e}")
                    await application.bot.send_message(
                        OWNER_ID, 
                        f"❌ **فشل قبول طلب الانضمام لـ {user_id} في {chat_id}**:\n"
                        f"السبب: {e}",
                        parse_mode="Markdown"
                    )

        except Exception as e:
            print(f"Error in handler_join_request: {e}")

# === القائمة الرئيسية (بوت) ===
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    if not await is_owner(update):
        return
    
    kb = [
        [InlineKeyboardButton("- API ID & HASH", callback_data="set_api")],
        [InlineKeyboardButton("• تسجيل دخول •", callback_data="login"),
         InlineKeyboardButton("• تسجيل خروج •", callback_data="logout")],
        [InlineKeyboardButton("• تسجيل خروج من كل الجلسات •", callback_data="logout_all")],
        [InlineKeyboardButton("• إضافة كليشة •", callback_data="add_message"),
         InlineKeyboardButton("• عرض الكلايش •", callback_data="show_messages")],
        [InlineKeyboardButton("• وضع توقيت •", callback_data="set_delay")],
        [InlineKeyboardButton("• إضافة مجموعة •", callback_data="add_group"),
         InlineKeyboardButton("• عرض المجموعات •", callback_data="show_groups")],
        [InlineKeyboardButton("• إدارة الهوية •", callback_data="manage_identities")],
        [InlineKeyboardButton("• المميزات الأخرى •", callback_data="tech_services_menu")],
        [InlineKeyboardButton("• تشغيل النشر التلقائي •", callback_data="start_auto_post"),
         InlineKeyboardButton("• إيقاف النشر التلقائي •", callback_data="stop_auto_post")],
        [InlineKeyboardButton("• معلومات الحساب •", callback_data="info")]
    ]
    
    status_msg = "مرحباً عزيزي في بوت النشر التلقائي:\n\n"
    if client and is_logged_in:
        user_info = await client.get_me()
        status_msg += f"🟢 **حالة الحساب:** متصل باسم: {user_info.first_name}\n"
    else:
        status_msg += "🔴 **حالة الحساب:** غير متصل. يرجى تسجيل الدخول.\n"
    
    if update.message:
        await update.message.reply_text(status_msg, reply_markup=InlineKeyboardMarkup(kb), parse_mode="Markdown")
    else:
        try:
            await context.bot.edit_message_text(
                chat_id=chat_id, 
                message_id=update.callback_query.message.message_id,
                text=status_msg, 
                reply_markup=InlineKeyboardMarkup(kb),
                parse_mode="Markdown"
            )
        except Exception:
            await context.bot.send_message(chat_id, "👋 مرحبًا بك في البوت\nاختر من القائمة:", reply_markup=InlineKeyboardMarkup(kb))


# === مهام Telethon المتقدمة ===

async def apply_identity(identity):
    global client, is_logged_in
    if not client or not is_logged_in:
        raise RuntimeError("لم يتم تسجيل الدخول إلى جلسة Telethon.")
    first = identity.get("first_name","")
    last = identity.get("last_name","")
    bio = identity.get("bio","")
    photo = identity.get("photo")
    try:
        await client(functions.account.UpdateProfileRequest(first_name=first, last_name=last, about=bio))
    except Exception as e:
        print("خطأ تحديث الاسم/البايو:", e)
    if photo and os.path.exists(photo):
        try:
            file = await client.upload_file(photo)
            await client(functions.photos.DeletePhotosRequest(await client(functions.photos.GetUserPhotosRequest(await client.get_me(), 0, 80))))
            await client(functions.photos.UploadProfilePhotoRequest(file=file))
        except Exception as e:
            print("خطأ رفع الصورة:", e)

async def run_identity_auto_task():
    global identity_auto_task, data
    try:
        while data.get("identity_auto", False):
            if data.get("identities"):
                idx = data.get("current_identity", 0) % len(data["identities"])
                identity = data["identities"][idx]
                try:
                    await apply_identity(identity)
                    data["current_identity"] = (idx + 1) % len(data["identities"])
                    save_data(data)
                except RuntimeError as re:
                    print(f"Telethon not logged in, stopping identity switch: {re}")
                    data["identity_auto"] = False 
                    save_data(data)
                    break
                except Exception as e:
                    print("خطأ عند تطبيق الهوية:", e)
            await asyncio.sleep(data.get("identity_delay", 3600))
    except asyncio.CancelledError:
        pass
    finally:
        identity_auto_task = None

async def run_username_squat_task(context: ContextTypes.DEFAULT_TYPE):
    global client, data, squatting_auto_task
    
    username_target = data["tech_services"].get("username_to_squat")
    delay = data["tech_services"].get("squatting_delay", 60)
    
    if not client or not is_logged_in or not data["tech_services"].get("squatting_auto", False) or not username_target:
        squatting_auto_task = None
        data["tech_services"]["squatting_auto"] = False
        save_data(data)
        return

    try:
        while data["tech_services"].get("squatting_auto", False):
            try:
                await client(functions.account.UpdateUsernameRequest(username=username_target))
                
                await context.bot.send_message(
                    OWNER_ID, 
                    f"✅ **نجاح التثبيت!** تم حجز اسم المستخدم: @{username_target}",
                    parse_mode="Markdown"
                )
                data["tech_services"]["squatting_auto"] = False
                save_data(data)
                break 

            except UsernameOccupiedError:
                print(f"[{username_target}] لا يزال محجوزاً. المحاولة التالية خلال {delay} ثانية.")
            except Exception as e:
                error_msg = str(e).upper()
                if "USERNAME_INVALID" in error_msg:
                    await context.bot.send_message(OWNER_ID, f"❌ اسم المستخدم: @{username_target} غير صالح. تم إيقاف الحجز.")
                    data["tech_services"]["squatting_auto"] = False
                    save_data(data)
                    break
                else:
                    print(f"خطأ غير متوقع أثناء محاولة حجز {username_target}: {e}")
                
            await asyncio.sleep(delay)
            
    except asyncio.CancelledError:
        print("Username squat task cancelled.")
    finally:
        squatting_auto_task = None

async def run_group_creation_task(context: ContextTypes.DEFAULT_TYPE):
    global client, data, group_creation_task
    config = data["tech_services"]["group_creation"]
    
    if not client or not is_logged_in or not config["is_running"]:
        group_creation_task = None
        config["is_running"] = False
        save_data(data)
        return

    today = str(date.today()) 
    
    try:
        while config["is_running"]:
            if data["last_creation_day"] != today:
                data["last_creation_day"] = today
                data["created_groups_today"] = 0
                save_data(data)
            
            if data["created_groups_today"] >= config["count"]:
                await context.bot.send_message(OWNER_ID, f"⚠️ **تنبيه:** تم الوصول للحد الأقصى ({config['count']}) من إنشاء المجموعات اليوم. سيتم الإيقاف.")
                config["is_running"] = False
                save_data(data)
                break
            
            try:
                today_date_str = date.today().strftime("%Y-%m-%d")
                title = f"مجموعة الترويج - تاريخ اليوم {today_date_str}" 
                group_about = f"مجموعة إعلانية تم إنشاؤها بتاريخ: {today_date_str}"
                
                result = await client(functions.channels.CreateChannelRequest(
                    title=title,
                    about=group_about,
                    megagroup=True
                ))
                group = result.chats[0]
                group_entity = await client.get_entity(group.id)
                
                await context.bot.send_message(OWNER_ID, f"🛠️ بدأ العمل على المجموعة: **{group.title}** (ID: {group.id})", parse_mode="Markdown")

                try:
                    await client(functions.channels.ToggleViewHistoryRequest(
                        channel=group_entity,
                        enabled=True
                    ))
                    print(f"✅ تم تفعيل ظهور سجل الرسائل للمجموعة: {group.title}")
                except Exception as e:
                    print(f"❌ خطأ في تفعيل ظهور سجل الرسائل: {e}")

                for i in range(1, config["messages_count"] + 1):
                    try:
                        await client.send_message(group_entity, message=str(i))
                        await asyncio.sleep(0.5)
                    except Exception as e:
                        print(f"❌ خطأ في إرسال الرسالة {i}: {e}")

                invite_link = None
                try:
                    invite_result = await client(functions.messages.ExportChatInviteRequest(
                        peer=group_entity,
                        expire_date=None, 
                        usage_limit=None, 
                        title=title
                    ))
                    invite_link = invite_result.link
                except Exception as e:
                    print(f"❌ خطأ في إنشاء رابط الدعوة: {e}")
                    
                if invite_link and config["output_channel"]:
                    try:
                        message_to_save = f"🔗 **رابط مجموعة جديدة:**\n[{title}]({invite_link})"
                        await client.send_message(config["output_channel"], message_to_save, link_preview=False)
                        await context.bot.send_message(OWNER_ID, f"✅ تم حفظ الرابط في القناة المحددة: {config['output_channel']}")
                    except ChannelInvalidError:
                        await context.bot.send_message(OWNER_ID, f"❌ القناة المحددة لحفظ الروابط غير صالحة: {config['output_channel']}. يرجى التحقق.")
                    except Exception as e:
                        await context.bot.send_message(OWNER_ID, f"❌ فشل إرسال الرابط إلى القناة: {e}")

                try:
                    await client(functions.channels.LeaveChannelRequest(group_entity))
                    data["created_groups_today"] += 1
                    data["total_groups_created"] = data.get("total_groups_created", 0) + 1 
                    save_data(data)
                    await context.bot.send_message(OWNER_ID, f"🚪 تم مغادرة المجموعة **{group.title}**. (تم إنشاء {data['created_groups_today']}/{config['count']} اليوم)")
                except Exception as e:
                    print(f"❌ خطأ أثناء مغادرة المجموعة: {e}")
                
            except FloodWaitError as fwe:
                 await context.bot.send_message(OWNER_ID, f"❌ خطأ: تم حظرك مؤقتاً من إنشاء المجموعات. انتظر {fwe.seconds} ثانية.")
                 await asyncio.sleep(fwe.seconds + 5)
            except Exception as e:
                await context.bot.send_message(OWNER_ID, f"❌ خطأ عام أثناء إنشاء المجموعة: {e}")
                print(f"Group creation failed: {e}")
                
            await asyncio.sleep(random.randint(10, 30))
            
    except asyncio.CancelledError:
        print("Group creation task cancelled.")
    finally:
        group_creation_task = None
        config["is_running"] = False
        save_data(data)

async def auto_post_all_groups(context: ContextTypes.DEFAULT_TYPE):
    global client, data, auto_posting, auto_task
    
    auto_posting = data.get("auto_posting", False)
    
    if not client or not data.get("groups") or not data.get("messages") or not auto_posting:
        if auto_posting:
             try:
                await context.bot.send_message(OWNER_ID, "❌ لا توجد مجموعات أو كليشات للنشر، تم إيقاف المهمة التلقائية.")
             except:
                pass
        auto_posting = False
        data["auto_posting"] = False
        auto_task = None
        save_data(data)
        return

    try:
        while auto_posting:
            if not data.get("messages"):
                break
            msg = random.choice(data["messages"])
            for group in data["groups"]:
                try:
                    await client.send_message(group, msg)
                    print(f"✅ تم الإرسال إلى {group}")
                except Exception as e:
                    print(f"❌ خطأ أثناء الإرسال إلى {group}: {e}")
            await asyncio.sleep(data.get("delay", 300))
    except asyncio.CancelledError:
        pass
    finally:
        auto_task = None
        data["auto_posting"] = False
        save_data(data)

# === دوال مساعدة ===
def save_identity_files_append(identity):
    try:
        name_line = (identity.get("first_name","") + (" " + identity.get("last_name","") if identity.get("last_name") else "")).strip()
        with open(NAMES_FILE, "a", encoding="utf-8") as f:
            f.write(name_line + "\n")
        with open(BIOS_FILE, "a", encoding="utf-8") as f:
            f.write(identity.get("bio","") + "\n")
    except Exception:
        pass

async def _display_identity(update: Update, context: ContextTypes.DEFAULT_TYPE, query):
    identities = data.get("identities", [])
    if not identities:
        try:
            await query.edit_message_text("❌ لا توجد هويات مسجلة.", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ رجوع للقائمة", callback_data="manage_identities")]]))
        except Exception:
            await context.bot.send_message(query.from_user.id, "❌ لا توجد هويات مسجلة.", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ رجوع للقائمة", callback_data="manage_identities")]]))
        return

    idx = data.get("current_identity", 0) % len(identities)
    data["current_identity"] = idx
    save_data(data)

    identity = identities[idx]
    caption = (
        f"• الهوية الحالية: **#{idx+1} من {len(identities)}**\n" 
        f"• **الاسم:** {identity.get('first_name','')} {identity.get('last_name','')}\n" 
        f"• **البايو:** {identity.get('bio','لا يوجد')} •"
    )
    kb = [
        [InlineKeyboardButton("• السابق •", callback_data="prev_identity"),
         InlineKeyboardButton("• التالي •", callback_data="next_identity")],
        [InlineKeyboardButton("• تطبيق الهوية الآن •", callback_data="apply_identity")],
        [InlineKeyboardButton("• حذف الهوية •", callback_data="delete_identity")],
        [InlineKeyboardButton("• رجوع للقائمة •", callback_data="manage_identities")]
    ]

    try:
        await query.edit_message_text(caption, reply_markup=InlineKeyboardMarkup(kb), parse_mode="Markdown")
    except Exception:
        await context.bot.send_message(query.from_user.id, caption, reply_markup=InlineKeyboardMarkup(kb), parse_mode="Markdown")

    photo = identity.get("photo")
    if photo and os.path.exists(photo):
        try:
            await context.bot.send_photo(
                chat_id=OWNER_ID, 
                photo=photo, 
                caption=f"📸 صورة الهوية الحالية لـ {identity.get('first_name','')}:"
            )
        except Exception:
            pass
            
async def _display_groups(update: Update, context: ContextTypes.DEFAULT_TYPE, query):
    groups = data.get("groups", [])
    msg = f"🗂️ المجموعات المسجلة ({len(groups)}):\n\n"
    if groups:
        for i, group_id in enumerate(groups):
            msg += f"**{i+1}.** `{group_id}`\n"
    else:
        msg += "❌ لا توجد مجموعات مسجلة حالياً."
    
    kb = [
        [InlineKeyboardButton("➕ إضافة مجموعة", callback_data="add_group")],
        [InlineKeyboardButton("🗑️ حذف الكل", callback_data="delete_all_groups")],
        [InlineKeyboardButton("⬅️ رجوع للقائمة الرئيسية", callback_data="menu_back")]
    ]
    
    await query.edit_message_text(msg, reply_markup=InlineKeyboardMarkup(kb), parse_mode="Markdown")

async def _display_messages(update: Update, context: ContextTypes.DEFAULT_TYPE, query):
    messages = data.get("messages", [])
    msg = f"📜 الكليشات المسجلة ({len(messages)}):\n\n"
    if messages:
        for i, message in enumerate(messages):
            display_msg = message[:50].replace('\n', ' ') + ('...' if len(message) > 50 else '')
            msg += f"**{i+1}.** {display_msg}\n"
    else:
        msg += "❌ لا توجد كليشات مسجلة حالياً."
        
    kb = [
        [InlineKeyboardButton("➕ إضافة كليشة", callback_data="add_message")],
        [InlineKeyboardButton("🗑️ حذف الكل", callback_data="delete_all_messages")],
        [InlineKeyboardButton("⬅️ رجوع للقائمة الرئيسية", callback_data="menu_back")]
    ]
    
    await query.edit_message_text(msg, reply_markup=InlineKeyboardMarkup(kb), parse_mode="Markdown")

async def tech_services_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    
    kb = [
        [InlineKeyboardButton("• تثبيت على يوزر •", callback_data="squatting_menu")],
        [InlineKeyboardButton("• انشاء كروبات تخزين•", callback_data="group_creation_menu")],
        [InlineKeyboardButton("• رجوع للقائمة الرئيسية • ", callback_data="menu_back")]
    ]
    
    await query.edit_message_text("⚙️ الخدمات التقنية المتقدمة\n\nاختر الخدمة المطلوبة:", reply_markup=InlineKeyboardMarkup(kb))

async def squatting_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    
    target = data["tech_services"].get("username_to_squat", "غير محدد")
    is_running = data["tech_services"].get("squatting_auto", False)
    delay = data["tech_services"].get("squatting_delay", 60)
    
    status_text = f"🛡️ تثبيت على اسم مستخدم\n\n"
    status_text += f"• **اسم المستخدم المستهدف:** @{target}\n"
    status_text += f"• **فترة المحاولة:** {delay} ثواني\n"
    status_text += f"• **الحالة:** **{'قيد التشغيل' if is_running else 'متوقف'}**"
    
    kb = [
        [InlineKeyboardButton("✏️ تحديد اسم المستخدم", callback_data="set_squat_username")],
        [InlineKeyboardButton("⏱️ تحديد فترة المحاولة", callback_data="set_squat_delay")],
        [InlineKeyboardButton("▶️ تشغيل التثبيت", callback_data="start_squat_task") if not is_running else InlineKeyboardButton("⏹️ إيقاف التثبيت", callback_data="stop_squat_task")],
        [InlineKeyboardButton("⬅️ رجوع للخدمات التقنية", callback_data="tech_services_menu")]
    ]
    
    await query.edit_message_text(status_text, reply_markup=InlineKeyboardMarkup(kb), parse_mode="Markdown")

async def group_creation_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    
    config = data["tech_services"]["group_creation"]
    
    today = str(date.today())
    if data["last_creation_day"] != today:
        data["created_groups_today"] = 0
        data["last_creation_day"] = today
        save_data(data)
    
    status_text = f"➕ إنشاء المجموعات الآلي\n\n"
    status_text += f"🔁 الحالة: **{'قيد التشغيل' if config['is_running'] else 'متوقف'}**\n"
    status_text += f"📊 الإنجاز اليومي: **{data['created_groups_today']}/{config['count']}**\n"
    status_text += f"🌐 العدد الكلي المنشأ: **{data.get('total_groups_created', 0)}**\n" 
    status_text += f"🔗 قناة حفظ الروابط: **{config['output_channel'] or 'غير محدد'}**"
    
    kb = [
        [InlineKeyboardButton("✏️ تحديد عدد المجموعات اليومي", callback_data="set_group_count")],
        [InlineKeyboardButton("🔗 تحديد قناة حفظ الروابط", callback_data="set_output_channel")],
        [InlineKeyboardButton("▶️ تشغيل الإنشاء", callback_data="start_group_creation") if not config['is_running'] else InlineKeyboardButton("⏹️ إيقاف الإنشاء", callback_data="stop_group_creation")],
        [InlineKeyboardButton("⬅️ رجوع للخدمات التقنية", callback_data="tech_services_menu")]
    ]
    await query.edit_message_text(status_text, reply_markup=InlineKeyboardMarkup(kb), parse_mode="Markdown")


# === معالج الأزرار الرئيسي ===
async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    global waiting_for, client, is_logged_in, squatting_auto_task, group_creation_task, auto_posting, auto_task, identity_auto_task, login_user_id
    
    query = update.callback_query
    await query.answer()
    action = query.data

    if not await is_owner(update):
        return

    if action == "menu_back" or action == "start":
        waiting_for = None
        await start(update, context) 
        return

    elif action == "set_api":
        waiting_for = "api_id"
        await query.edit_message_text("🔢 أرسل API ID الآن:")

    elif action == "login":
        if not data.get("api_id") or not data.get("api_hash"):
            await query.edit_message_text("⚠️ يجب إدخال API ID و API HASH أولاً!", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ رجوع", callback_data="start")]]))
            return
            
        await init_client() 

        if is_logged_in:
            user_info = await client.get_me()
            await query.edit_message_text(f"✅ أنت مسجل الدخول بالفعل باسم: {user_info.first_name}.", 
                                          reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ رجوع", callback_data="start")]]))
            return
        
        login_user_id = query.from_user.id
        waiting_for = "phone_number" 
        await query.edit_message_text("📱 أرسل رقم الهاتف مع الكود الدولي (مثلاً +964750...):")
        
    elif action == "logout":
        if client and is_logged_in:
            try:
                if auto_task and not auto_task.done(): auto_task.cancel()
                if identity_auto_task and not identity_auto_task.done(): identity_auto_task.cancel()
                if squatting_auto_task and not squatting_auto_task.done(): squatting_auto_task.cancel()
                if group_creation_task and not group_creation_task.done(): group_creation_task.cancel()
                
                await client.log_out()
                is_logged_in = False
                data["auto_posting"] = False
                data["identity_auto"] = False
                data["tech_services"]["squatting_auto"] = False
                data["tech_services"]["group_creation"]["is_running"] = False
                save_data(data)
                
                await query.edit_message_text("🚪 تم تسجيل الخروج بنجاح. تم إيقاف جميع المهام التلقائية.")
            except Exception as e:
                await query.edit_message_text(f"❌ فشل تسجيل الخروج: {e}")
            finally:
                await start(update, context)
        else:
            await query.edit_message_text("⚠️ أنت غير مسجل الدخول أصلاً.")
            await start(update, context)
             
    elif action == "logout_all":
        try:
            session_file = f"{SESSION_NAME}.session"
            if os.path.exists(session_file):
                if auto_task and not auto_task.done(): auto_task.cancel()
                if identity_auto_task and not identity_auto_task.done(): identity_auto_task.cancel()
                if squatting_auto_task and not squatting_auto_task.done(): squatting_auto_task.cancel()
                if group_creation_task and not group_creation_task.done(): group_creation_task.cancel()
                
                if client and client.is_connected():
                    await client.disconnect()
                
                os.remove(session_file)
                is_logged_in = False
                client = None
                
                data["auto_posting"] = False
                data["identity_auto"] = False
                data["tech_services"]["squatting_auto"] = False
                data["tech_services"]["group_creation"]["is_running"] = False
                save_data(data)
                
                await query.edit_message_text("✅ تم حذف ملف الجلسة وتسجيل الخروج من كل الأجهزة. يرجى تسجيل الدخول مجدداً.")
            else:
                 await query.edit_message_text("⚠️ لا يوجد ملف جلسة لحذفه.")
        except Exception as e:
            await query.edit_message_text(f"❌ خطأ أثناء محاولة حذف الجلسة: {e}")
        finally:
            await start(update, context)

    elif action == "show_groups":
        if not data["groups"]:
            await query.edit_message_text("❌ لا توجد مجموعات حالياً.")
        else:
            keyboard = [
                [InlineKeyboardButton(f"{g} ❌", callback_data=f"delete_group_{g}")]
                for g in data["groups"]
            ]
            await query.edit_message_text(
                "📂 المجموعات المسجلة:",
                reply_markup=InlineKeyboardMarkup(keyboard)
            )
    elif action.startswith("delete_group_"):
        group_to_delete = action.replace("delete_group_", "")
        if group_to_delete in data["groups"]:
            data["groups"].remove(group_to_delete)
            save_data(data)
            await query.edit_message_text(f"🗑️ تم حذف المجموعة: {group_to_delete}")
        else:
            await query.answer("❌ هذه المجموعة غير موجودة.", show_alert=True)

    elif action == "add_group":
        waiting_for = "add_group"
        await query.edit_message_text("أرسل معرف المجموعة (Username أو ID):")

    elif action == "show_messages":
        if not data["messages"]:
            await query.edit_message_text("❌ لا توجد كليشات حالياً.")
        else:
            keyboard = [
                [InlineKeyboardButton(f"🗑 حذف الكليشة {i+1}", callback_data=f"delete_msg_{i}")]
                for i, _ in enumerate(data["messages"])
            ]
            msg_list = "\n\n".join([f"{i+1}. {m}" for i, m in enumerate(data["messages"])])
            await query.edit_message_text(
                f"📂 الكليشات الحالية:\n\n{msg_list}",
                reply_markup=InlineKeyboardMarkup(keyboard)
            )

    elif action.startswith("delete_msg_"):
        try:
            idx = int(action.split("_")[-1])
            deleted = data["messages"].pop(idx)
            save_data(data)
            await query.edit_message_text(f"🗑️ تم حذف الكليشة:\n\n{deleted}")
        except Exception as e:
            await query.edit_message_text(f"❌ خطأ أثناء الحذف: {e}")

    elif action == "add_message":
        waiting_for = "add_message"
        await query.edit_message_text("أرسل الكليشة الجديدة للنشر:")
    
    elif action == "set_delay":
        waiting_for = "set_delay"
        await query.edit_message_text(f"⏱️ أرسل فترة التوقف بين كل نشر (بالثواني). القيمة الحالية: {data.get('delay', 300)} ثانية.")

    elif action == "info":
        info_msg = f"👤 **معلومات الحساب:**\n"
        if is_logged_in:
            user_info = await client.get_me()
            info_msg += f"• الاسم: {user_info.first_name} {user_info.last_name or ''}\n"
            info_msg += f"• اليوزر: @{user_info.username or 'لا يوجد'}\n"
            info_msg += f"• رقم الهاتف: {user_info.phone}\n"
        else:
            info_msg += "• **غير متصل**\n"
        
        info_msg += f"\n⚙️ **إعدادات البوت:**\n"
        info_msg += f"• عدد الكليشات: {len(data.get('messages', []))}\n"
        info_msg += f"• عدد المجموعات: {len(data.get('groups', []))}\n"
        info_msg += f"• النشر التلقائي: {'🟢 مفعل' if data.get('auto_posting') else '🔴 متوقف'}\n"
        info_msg += f"• تبديل الهوية التلقائي: {'🟢 مفعل' if data.get('identity_auto') else '🔴 متوقف'}\n"
        
        await query.edit_message_text(info_msg, parse_mode="Markdown", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ رجوع", callback_data="menu_back")]]))


    elif action == "start_auto_post":
        if not client or not is_logged_in:
            await query.edit_message_text("❌ يجب تسجيل الدخول أولاً.")
            return
        if not data.get("groups") or not data.get("messages"):
            await query.edit_message_text("❌ يجب إضافة مجموعات وكليشات قبل التشغيل.")
            return
        if data.get("auto_posting"):
            await query.edit_message_text("⚠️ النشر التلقائي قيد التشغيل بالفعل.")
            return

        data["auto_posting"] = True
        save_data(data)
        if not auto_task or auto_task.done():
            auto_task = asyncio.create_task(auto_post_all_groups(context))
            
        await query.edit_message_text("✅ تم تشغيل النشر التلقائي بنجاح.", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ رجوع", callback_data="menu_back")]]))

    elif action == "stop_auto_post":
        if not data.get("auto_posting"):
            await query.edit_message_text("⚠️ النشر التلقائي متوقف بالفعل.")
            return

        data["auto_posting"] = False
        save_data(data)
        if auto_task and not auto_task.done():
            auto_task.cancel()
            
        await query.edit_message_text("⏸️ تم إيقاف النشر التلقائي.", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ رجوع", callback_data="menu_back")]]))

    elif action == "tech_services_menu":
        await tech_services_menu(update, context)
    elif action == "squatting_menu":
        await squatting_menu(update, context)
    elif action == "group_creation_menu":
        await group_creation_menu(update, context)

    elif action == "set_squat_username":
        waiting_for = "squat_username"
        await query.edit_message_text(" أرسل اسم المستخدم الذي تريد حجزه (بدون @):")

    elif action == "set_squat_delay":
        waiting_for = "squat_delay"
        await query.edit_message_text("⏱️ أرسل الفترة بين كل محاولة حجز (بالثواني، مثلاً 60):")

    elif action == "start_squat_task":
        if not data["tech_services"].get("username_to_squat"):
            await query.edit_message_text("❌ يجب تحديد اسم مستخدم أولاً.")
            return
        if not client or not is_logged_in:
             await query.edit_message_text("❌ يجب تسجيل الدخول إلى جلسة Telethon أولاً.")
             return
             
        data["tech_services"]["squatting_auto"] = True
        save_data(data)
        
        if not squatting_auto_task or squatting_auto_task.done():
             squatting_auto_task = asyncio.create_task(run_username_squat_task(context))
             
        await query.edit_message_text(f"✅ تم تشغيل محاولة حجز اسم المستخدم: **@{data['tech_services']['username_to_squat']}**", parse_mode="Markdown", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ رجوع", callback_data="squatting_menu")]]))
        
    elif action == "stop_squat_task":
        if not data["tech_services"].get("squatting_auto"):
            await query.edit_message_text("⚠️ الحجز متوقف بالفعل.")
            return
            
        data["tech_services"]["squatting_auto"] = False
        save_data(data)
        
        if squatting_auto_task and not squatting_auto_task.done():
            squatting_auto_task.cancel()
        await query.edit_message_text("⏸️ تم إيقاف مهمة الحجز.", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ رجوع", callback_data="squatting_menu")]]))

    elif action == "set_group_count":
        waiting_for = "group_creation_count"
        await query.edit_message_text(f"✏️ أرسل العدد اليومي الأقصى لإنشاء المجموعات (الحد الحالي هو {data['tech_services']['group_creation']['count']}):")

    elif action == "set_output_channel":
        waiting_for = "group_output_channel"
        await query.edit_message_text("🔗 أرسل رابط (مثلاً t.me/username) أو ايدي (مثلاً -100xxxxxxxxxx) القناة التي تريد حفظ روابط المجموعات فيها:")

    elif action == "start_group_creation":
        config = data["tech_services"]["group_creation"]
        if not config["output_channel"]:
            await query.edit_message_text("❌ يجب تحديد قناة حفظ الروابط أولاً.")
            return
        if not client or not is_logged_in:
             await query.edit_message_text("❌ يجب تسجيل الدخول إلى جلسة Telethon أولاً.")
             return
             
        config["is_running"] = True
        save_data(data)
        
        if not group_creation_task or group_creation_task.done():
             group_creation_task = asyncio.create_task(run_group_creation_task(context))
             
        await query.edit_message_text(f"✅ تم تشغيل مهمة إنشاء المجموعات. الحد اليومي: **{config['count']}**.", parse_mode="Markdown", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ رجوع", callback_data="group_creation_menu")]]))

    elif action == "stop_group_creation":
        config = data["tech_services"]["group_creation"]
        if not config["is_running"]:
            await query.edit_message_text("⚠️ مهمة الإنشاء متوقفة بالفعل.")
            return
            
        config["is_running"] = False
        save_data(data)
        
        if group_creation_task and not group_creation_task.done():
            group_creation_task.cancel()
        await query.edit_message_text("⏸️ تم إيقاف مهمة إنشاء المجموعات.", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ رجوع", callback_data="group_creation_menu")]]))

    elif action == "manage_identities":
        identities_count = len(data.get('identities', []))
        current_idx = data.get("current_identity", 0)
        
        msg = "🆔 إدارة الهويات:\n\n"
        kb = []
        if identities_count > 0:
            current_display_index = (current_idx % identities_count) + 1
            msg += f"✅ يوجد **{identities_count}** هوية مسجلة.\n"
            msg += f"🎭 الهوية الحالية المعروضة: **#{current_display_index}**"
            kb.append([InlineKeyboardButton("👁️ عرض/تعديل الهوية الحالية", callback_data="identity_show")])
        else:
            msg += "❌ لا توجد هويات مسجلة حاليًا."
        
        kb.extend([
            [InlineKeyboardButton("➕ إضافة هوية جديدة", callback_data="identity_add")],
            [InlineKeyboardButton("⏱️ إعدادات التبديل التلقائي", callback_data="identity_settings")],
            [InlineKeyboardButton("⬅️ رجوع للقائمة الرئيسية", callback_data="menu_back")]
        ])
        await query.edit_message_text(msg, reply_markup=InlineKeyboardMarkup(kb), parse_mode="Markdown")

    elif action == "identity_show":
        await _display_identity(update, context, query)

    elif action == "prev_identity":
        if data.get("identities"):
            data["current_identity"] = (data.get("current_identity",0) - 1 + len(data["identities"])) % len(data["identities"])
            save_data(data)
            await _display_identity(update, context, query)

    elif action == "next_identity":
        if data.get("identities"):
            data["current_identity"] = (data.get("current_identity",0) + 1) % len(data["identities"])
            save_data(data)
            await _display_identity(update, context, query)
            
    elif action == "apply_identity":
         if not client or not is_logged_in:
             await query.edit_message_text("❌ يجب تسجيل الدخول إلى جلسة Telethon أولاً.")
             return
         if data.get("identities"):
             idx = data.get("current_identity", 0) % len(data["identities"])
             identity = data["identities"][idx]
             try:
                 await apply_identity(identity)
                 await query.edit_message_text(f"✅ تم تطبيق الهوية **#{idx+1}** بنجاح.", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ رجوع", callback_data="identity_show")]]))
             except Exception as e:
                 await query.edit_message_text(f"❌ فشل تطبيق الهوية: {e}", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ رجوع", callback_data="identity_show")]]))
         else:
             await query.edit_message_text("❌ لا توجد هويات للتطبيق.")

    elif action == "delete_identity":
        idx = data.get("current_identity",0)
        if data.get("identities"):
            deleted = data["identities"].pop(idx)
            photo_path = deleted.get("photo")
            if photo_path and os.path.exists(photo_path):
                try: os.remove(photo_path)
                except: pass
            if data.get("current_identity",0) >= len(data.get("identities",[])):
                data["current_identity"] = 0
            save_data(data)
            await query.edit_message_text(f"🗑️ تم حذف الهوية: {deleted.get('first_name','')} {deleted.get('last_name','')}", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ إدارة الهويات", callback_data="manage_identities")]]))
        else:
            await query.edit_message_text("❌ لا توجد هويات للحذف.")

    elif action == "identity_settings":
        info = f"🆔 عدد الهويات: {len(data.get('identities',[]))}\n" \
               f"⏱️ فترة التبديل: {data.get('identity_delay',3600)} ثانية\n" \
               f"🔁 التبديل التلقائي مفعل: {'نعم' if data.get('identity_auto') else 'لا'}"
        
        kb = [
            [InlineKeyboardButton("⏱️ ضبط فترة التبديل", callback_data="identity_set_interval")],
            [InlineKeyboardButton("🔁 تشغيل التبديل التلقائي", callback_data="identity_start")],
            [InlineKeyboardButton("⏸️ إيقاف التبديل التلقائي", callback_data="identity_stop")],
            [InlineKeyboardButton("⬅️ رجوع لإدارة الهويات", callback_data="manage_identities")]
        ]
        await query.edit_message_text(info, reply_markup=InlineKeyboardMarkup(kb))

    elif action == "identity_add":
        waiting_for = "add_identity_first"
        pending_identity.clear()
        await query.edit_message_text("✏️ أرسل الاسم الأول للهوية الجديدة:")

    elif action == "identity_set_interval":
        waiting_for = "identity_delay"
        await query.edit_message_text("⏱️ أرسل فترة تبديل الهويات بالثواني (مثلاً 3600):")

    elif action == "identity_start":
        if data.get("identity_auto"):
            await query.edit_message_text("⚠️ التبديل التلقائي مفعل بالفعل.")
            return
        if not client or not is_logged_in:
            await query.edit_message_text("❌ يجب تسجيل الدخول إلى جلسة Telethon أولاً.")
            return
        if not data.get("identities"):
            await query.edit_message_text("❌ لا توجد هويات لتبديلها.")
            return
        data["identity_auto"] = True
        save_data(data)
        if not identity_auto_task or identity_auto_task.done():
            identity_auto_task = asyncio.create_task(run_identity_auto_task())
        await query.edit_message_text("🔁 تم تشغيل التبديل التلقائي.", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ رجوع", callback_data="identity_settings")]]))
        
    elif action == "identity_stop":
        if not data.get("identity_auto"):
            await query.edit_message_text("⚠️ التبديل التلقائي متوقف بالفعل.")
            return
        
        data["identity_auto"] = False
        save_data(data)
        if identity_auto_task and not identity_auto_task.done():
            identity_auto_task.cancel()
        await query.edit_message_text("⏸️ تم إيقاف التبديل التلقائي.", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ رجوع", callback_data="identity_settings")]]))

# === معالج الرسائل النصية المُصلح ===
async def text_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    global waiting_for, client, is_logged_in, data, login_user_id, pending_identity
    
    if not await is_owner(update):
        return

    text = update.message.text
    chat_id = update.effective_chat.id
    
    # 1. معالجة إدخال API ID
    if waiting_for == "api_id" and chat_id == OWNER_ID:
        try:
            data["api_id"] = int(text)
            waiting_for = "api_hash"
            save_data(data)
            await update.message.reply_text("✅ تم حفظ API ID. أرسل الآن API HASH:")
        except ValueError:
            await update.message.reply_text("❌ API ID يجب أن يكون رقماً صحيحاً.")
            
    # 2. معالجة إدخال API HASH
    elif waiting_for == "api_hash" and chat_id == OWNER_ID:
        data["api_hash"] = text.strip()
        waiting_for = None
        save_data(data)
        await update.message.reply_text("✅ تم حفظ API HASH. يمكنك الآن تسجيل الدخول.", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("• تسجيل دخول •", callback_data="login")]]))

    # 3. معالجة إدخال الهاتف (تسجيل الدخول)
    elif waiting_for == "phone_number" and chat_id == login_user_id:
        phone = text.strip().replace(" ", "")
        
        if not re.match(r'^\+\d{10,15}$', phone):
             await update.message.reply_text("❌ صيغة رقم الهاتف غير صحيحة. يرجى إرساله بالصيغة الدولية (+country code):")
             return

        data["phone"] = phone
        
        # FIX: تم تصحيح 'await client.is_connected()' إلى 'client.is_connected()' لأنها دالة عادية وليست async
        if not client or not client.is_connected():
            await update.message.reply_text("⏳ الاتصال غير جاهز، جاري إعادة التهيئة...")
            await init_client()

        if not client or not client.is_connected():
             await update.message.reply_text("❌ فشل الاتصال بخوادم تيليجرام. يرجى التحقق من API/HASH وإعادة المحاولة.")
             waiting_for = None
             return

        try:
            await update.message.reply_text("⏳ جاري إرسال الرمز، يرجى الانتظار...")
            await client.send_code_request(phone)
            waiting_for = "login_code" 
            await update.message.reply_text("📩 تم إرسال رمز الدخول. أرسل الرمز الآن:")
        except FloodWaitError as fwe:
            await update.message.reply_text(f"❌ خطأ: تم حظرك مؤقتاً من طلب الرمز. يرجى الانتظار {fwe.seconds} ثانية.")
            waiting_for = None
        except Exception as e:
            await update.message.reply_text(f"❌ فشل إرسال رمز الدخول: {e}.\n\nتأكد من صحة الرقم وأنه لم يتم حظره.")
            waiting_for = None
            
    # 4. معالجة إدخال رمز الدخول
    elif waiting_for == "login_code" and chat_id == login_user_id:
        try:
            await client.sign_in(data["phone"], text)
            
            is_logged_in = True
            save_data(data)
            waiting_for = None

            await update.message.reply_text("✅ تم تسجيل الدخول بنجاح!")
            await setup_join_request_listener(client, context.application)
            await start(update, context) 
            
        except SessionPasswordNeededError:
            waiting_for = "password"
            await update.message.reply_text("🔒 الحساب يتطلب تحقق بخطوتين، أرسل كلمة المرور:")
        except Exception as e:
            await update.message.reply_text(f"❌ خطأ أثناء تسجيل الدخول بالرمز: {e}")
            waiting_for = None

    # 5. معالجة إدخال كلمة المرور
    elif waiting_for == "password" and chat_id == login_user_id:
        try:
            await client.sign_in(password=text)
            
            is_logged_in = True
            data["password"] = text
            save_data(data)
            waiting_for = None
            
            await update.message.reply_text("✅ تم تسجيل الدخول بنجاح!")
            await setup_join_request_listener(client, context.application)
            await start(update, context)
            
        except Exception as e:
            await update.message.reply_text(f"❌ كلمة المرور غير صحيحة أو حدث خطأ: {e}")
            waiting_for = None
            
    elif waiting_for == "add_message":
        data["messages"].append(text)
        save_data(data)
        await update.message.reply_text("✅ تم إضافة الكليشة بنجاح.", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ رجوع للقائمة الرئيسية", callback_data="menu_back")]]))
        waiting_for = None
        
    elif waiting_for == "add_group":
        group_identifier = text.strip()
        if group_identifier not in data["groups"]:
            data["groups"].append(group_identifier)
            save_data(data)
            await update.message.reply_text(f"✅ تم إضافة المجموعة `{group_identifier}` بنجاح.", parse_mode="Markdown", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ رجوع للقائمة الرئيسية", callback_data="menu_back")]]))
        else:
             await update.message.reply_text(f"⚠️ المجموعة `{group_identifier}` موجودة بالفعل.", parse_mode="Markdown", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ رجوع للقائمة الرئيسية", callback_data="menu_back")]]))
        waiting_for = None
        
    elif waiting_for == "set_delay":
        try:
            new_delay = int(text.strip())
            if new_delay < 30:
                 await update.message.reply_text("⚠️ يجب أن تكون الفترة 30 ثانية أو أكثر.")
                 return
            data["delay"] = new_delay
            save_data(data)
            await update.message.reply_text(f"✅ تم ضبط فترة النشر التلقائي إلى {new_delay} ثانية.", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ رجوع للقائمة الرئيسية", callback_data="menu_back")]]))
        except ValueError:
            await update.message.reply_text("❌ قيمة التوقيت غير صحيحة. يجب أن تكون رقماً.")
        finally:
             waiting_for = None

    elif waiting_for == "squat_username":
        username = text.strip().lstrip('@')
        data["tech_services"]["username_to_squat"] = username
        save_data(data)
        await update.message.reply_text(f"✅ تم تحديد اسم المستخدم المستهدف: @{username}", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ رجوع", callback_data="squatting_menu")]]))
        waiting_for = None
        
    elif waiting_for == "squat_delay":
        try:
            delay = int(text.strip())
            if delay < 10:
                 await update.message.reply_text("⚠️ يجب أن تكون الفترة 10 ثواني أو أكثر.")
                 return
            data["tech_services"]["squatting_delay"] = delay
            save_data(data)
            await update.message.reply_text(f"✅ تم ضبط فترة التثبيت إلى {delay} ثانية.", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ رجوع", callback_data="squatting_menu")]]))
        except ValueError:
            await update.message.reply_text("❌ قيمة التوقيت غير صحيحة. يجب أن تكون رقماً.")
        finally:
             waiting_for = None

    elif waiting_for == "group_creation_count":
        try:
            count = int(text.strip())
            if count <= 0:
                 await update.message.reply_text("⚠️ يجب أن يكون العدد أكبر من صفر.")
                 return
            data["tech_services"]["group_creation"]["count"] = count
            save_data(data)
            await update.message.reply_text(f"✅ تم ضبط الحد الأقصى لإنشاء المجموعات إلى {count} مجموعة يومياً.", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ رجوع", callback_data="group_creation_menu")]]))
        except ValueError:
            await update.message.reply_text("❌ القيمة غير صحيحة. يجب أن تكون رقماً.")
        finally:
             waiting_for = None
             
    elif waiting_for == "group_output_channel":
        channel = text.strip()
        data["tech_services"]["group_creation"]["output_channel"] = channel
        save_data(data)
        await update.message.reply_text(f"✅ تم تعيين قناة حفظ الروابط إلى: {channel}", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ رجوع", callback_data="group_creation_menu")]]))
        waiting_for = None
        
    elif waiting_for == "add_identity_first":
        pending_identity["first_name"] = text.strip()
        waiting_for = "add_identity_last"
        await update.message.reply_text("✏️ أرسل الاسم الأخير للهوية (أرسل '-' إذا لا يوجد):")
        
    elif waiting_for == "add_identity_last":
        last_name = text.strip()
        pending_identity["last_name"] = last_name if last_name != "-" else ""
        waiting_for = "add_identity_bio"
        await update.message.reply_text("✏️ أرسل البايو (الوصف) للهوية (أرسل '-' إذا لا يوجد):")

    elif waiting_for == "add_identity_bio":
        bio = text.strip()
        pending_identity["bio"] = bio if bio != "-" else ""
        waiting_for = "add_identity_photo"
        await update.message.reply_text("📸 أرسل صورة شخصية للهوية (صورة واحدة فقط).")
        
    elif waiting_for == "identity_delay":
        try:
            delay = int(text.strip())
            if delay < 60:
                 await update.message.reply_text("⚠️ يجب أن تكون الفترة 60 ثانية أو أكثر.")
                 return
            data["identity_delay"] = delay
            save_data(data)
            await update.message.reply_text(f"✅ تم ضبط فترة تبديل الهوية إلى {delay} ثانية.", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ رجوع", callback_data="identity_settings")]]))
        except ValueError:
            await update.message.reply_text("❌ قيمة التوقيت غير صحيحة. يجب أن تكون رقماً.")
        finally:
             waiting_for = None

# === معالج الصور ===
async def handle_photo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    global waiting_for, pending_identity
    chat_id = update.effective_chat.id
    
    if chat_id != OWNER_ID: return
    
    if waiting_for == "add_identity_photo":
        try:
            photo_file = update.message.photo[-1]
            file_id = photo_file.file_id
            
            new_file = await context.bot.get_file(file_id)
            file_name = f"identity_{len(data['identities']) + 1}_{os.urandom(4).hex()}.jpg"
            file_path = os.path.join(PHOTOS_DIR, file_name)
            
            await new_file.download_to_drive(file_path)
            
            pending_identity["photo"] = file_path
            data["identities"].append(pending_identity.copy())
            save_identity_files_append(pending_identity)
            save_data(data)
            
            await update.message.reply_text(f"✅ تم إضافة الهوية **{pending_identity.get('first_name')}** بالصورة بنجاح.", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ إدارة الهويات", callback_data="manage_identities")]]))
            
        except Exception as e:
            await update.message.reply_text(f"❌ خطأ أثناء حفظ الصورة: {e}")
        finally:
            pending_identity.clear()
            waiting_for = None

# === وظيفة التشغيل عند بدء البوت ===
async def post_init_tasks(application: Application):
    global client, is_logged_in, auto_task, identity_auto_task, squatting_auto_task, group_creation_task
    
    await init_client()

    if client and is_logged_in:
        await setup_join_request_listener(client, application)
        print("🟢 تم تفعيل مُستمع طلبات الانضمام الفوري للطلبات الجديدة.")

    if data.get("auto_posting") and (not auto_task or auto_task.done()):
        auto_task = asyncio.create_task(auto_post_all_groups(application)) 
        print("▶️ استئناف مهمة النشر التلقائي.")
            
    if data.get("identity_auto") and (not identity_auto_task or identity_auto_task.done()):
        identity_auto_task = asyncio.create_task(run_identity_auto_task())
        print("🔁 استئناف مهمة تبديل الهوية التلقائي.")

    if data["tech_services"].get("squatting_auto") and (not squatting_auto_task or squatting_auto_task.done()):
        squatting_auto_task = asyncio.create_task(run_username_squat_task(application)) 
        print("🛡️ استئناف مهمة تثبيت اليوزر.")

    if data["tech_services"]["group_creation"].get("is_running") and (not group_creation_task or group_creation_task.done()):
        group_creation_task = asyncio.create_task(run_group_creation_task(application))
        print("➕ استئناف مهمة إنشاء المجموعات.")
    

# === الدالة الرئيسية للتشغيل ===
def main():
    application = ApplicationBuilder().token(BOT_TOKEN).build()
    
    application.post_init = post_init_tasks
    
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CallbackQueryHandler(button_handler))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND & filters.User(OWNER_ID), text_handler))
    application.add_handler(MessageHandler(filters.PHOTO & filters.User(OWNER_ID), handle_photo))
    
    print("🤖 البوت يعمل...")
    application.run_polling(drop_pending_updates=True) 

if __name__ == '__main__':
    main()