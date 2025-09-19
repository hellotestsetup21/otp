# -*- coding: utf-8 -*-
"""
This is a complete, self-contained Telegram bot for an OTP service.
It runs on Termux using long polling and stores all data in a single file SQLite database.
This version is updated to be modular and fully functional.
"""

# --- Import necessary libraries ---
import os
import secrets
import string
import qrcode
import logging
import time
import sqlite3
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, InputMediaPhoto
from telegram.error import TelegramError
from telegram.ext import (
    ApplicationBuilder,
    CommandHandler,
    MessageHandler,
    ContextTypes,
    CallbackQueryHandler,
    ConversationHandler,
    filters,
)

# Configure logging to show information and errors in the console
logging.basicConfig(format='%(asctime)s - %(name)s - %(levelname)s - %(message)s', level=logging.INFO)
logger = logging.getLogger(__name__)

# --- Basic Configuration ---
# You MUST replace these with your own Bot Token and Admin User ID.
TOKEN = "8283722161:AAGwykjdyy527UBf0mqRZAJX4qJYFKfUgCE"
ADMIN_ID = 1928631932  # Replace with your Telegram User ID (as an integer)
UPI_ID = "krishpatel284@fam"
SUPPORT_LINK = "https://t.me/patelkrish_99"
DB_FILE = '1bot2.db'

# --- Conversation States for multi-step processes ---
(
    ADD_NUMBER_CATEGORY,
    ADD_NUMBER_NUMBER,
    ADD_NUMBER_PRICE,
    ADD_NUMBER_COUNTRY,
    ADD_NUMBER_DETAILS,
    BROADCAST_MESSAGE,
    CREATE_COUPON_COUNT,
    CREATE_COUPON_VALUE,
    CLAIM_COUPON,
    REPLY_OTP_TO_USER,
    SET_DEPOSIT_UTR,
    BAN_USER_ID,
    UNBAN_USER_ID,
    ADD_CHANNEL_ID,
    ADD_CHANNEL_INVITE,
    REMOVE_CHANNEL_ID,
    ADD_BALANCE_USER_ID,
    ADD_BALANCE_AMOUNT,
    REMOVE_BALANCE_USER_ID,
    REMOVE_BALANCE_AMOUNT,
    SET_BONUS_VALUE,
    REJECT_DEPOSIT_REASON,
    GET_DEPOSIT_AMOUNT,
    BROADCAST_BUTTON_CHOICE,
    BROADCAST_MEDIA,
    ASK_FOR_BUTTON_TEXT,
    ASK_FOR_BUTTON_URL,
) = range(27)


# --- Database Setup and Helper Functions ---

def setup_database():
    """Connects to the database and creates tables if they don't exist."""
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("""CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY, balance REAL DEFAULT 0.0, purchased_count INTEGER DEFAULT 0, is_banned BOOLEAN DEFAULT FALSE)""")
    c.execute("""CREATE TABLE IF NOT EXISTS numbers (number_id TEXT PRIMARY KEY, category TEXT, number TEXT, price REAL, country TEXT, details TEXT, status TEXT, buyer_id INTEGER)""")
    c.execute("""CREATE TABLE IF NOT EXISTS deposits (deposit_id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, utr TEXT, photo_id TEXT, status TEXT, timestamp REAL, amount REAL)""")
    c.execute("""CREATE TABLE IF NOT EXISTS coupons (code TEXT PRIMARY KEY, value REAL, usage_limit INTEGER, used_count INTEGER DEFAULT 0)""")
    c.execute("""CREATE TABLE IF NOT EXISTS channels (id INTEGER PRIMARY KEY, title TEXT, invite_link TEXT)""")
    c.execute("""CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT)""")
    c.execute("""CREATE TABLE IF NOT EXISTS admins (id INTEGER PRIMARY KEY)""")
    conn.commit()

    c.execute("INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)", ('maintenance_mode', 'False'))
    c.execute("INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)", ('bonus_value', '0.1'))
    c.execute("INSERT OR IGNORE INTO admins (id) VALUES (?)", (ADMIN_ID,))
    conn.commit()
    conn.close()

def get_user(user_id):
    """Retrieves or creates a user entry in the database."""
    conn = sqlite3.connect(DB_FILE)
    conn.row_factory = sqlite3.Row
    c = conn.cursor()
    c.execute("SELECT * FROM users WHERE id = ?", (user_id,))
    user_data = c.fetchone()
    if not user_data:
        c.execute("INSERT INTO users (id) VALUES (?)", (user_id,))
        conn.commit()
        c.execute("SELECT * FROM users WHERE id = ?", (user_id,))
        user_data = c.fetchone()
    conn.close()
    return dict(user_data)

def save_user(user_data):
    """Saves a user entry to the database."""
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("UPDATE users SET balance = ?, purchased_count = ?, is_banned = ? WHERE id = ?",
              (user_data['balance'], user_data['purchased_count'], user_data['is_banned'], user_data['id']))
    conn.commit()
    conn.close()

def get_setting(key):
    """Retrieves a setting from the database."""
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("SELECT value FROM settings WHERE key = ?", (key,))
    value = c.fetchone()
    conn.close()
    if value is None:
        return None
    return value[0] == 'True' if key == 'maintenance_mode' else float(value[0])

def set_setting(key, value):
    """Updates a setting in the database."""
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("UPDATE settings SET value = ? WHERE key = ?", (str(value), key))
    conn.commit()
    conn.close()

def is_admin(user_id):
    """Checks if a user is an admin."""
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("SELECT * FROM admins WHERE id = ?", (user_id,))
    is_admin = c.fetchone() is not None
    conn.close()
    return is_admin

def generate_qr(data, filename='qr_code.png'):
    """Generates a QR code image from a given string."""
    qr = qrcode.QRCode(version=1, error_correction=qrcode.constants.ERROR_CORRECT_L, box_size=10, border=4)
    qr.add_data(data)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white")
    img.save(filename)
    return filename

def generate_random_code(length=10):
    """Generates a random alphanumeric string for coupons."""
    chars = string.ascii_uppercase + string.digits
    return ''.join(secrets.choice(chars) for _ in range(length))

def get_available_numbers():
    """Retrieves and sorts available numbers by price (highest first)."""
    conn = sqlite3.connect(DB_FILE)
    conn.row_factory = sqlite3.Row
    c = conn.cursor()
    c.execute("SELECT * FROM numbers WHERE status = 'available' ORDER BY price DESC")
    numbers = [dict(row) for row in c.fetchall()]
    conn.close()
    return numbers

def paginate_list(items, page, per_page=10):
    """Returns a slice of a list for pagination."""
    start = (page - 1) * per_page
    end = start + per_page
    return items[start:end]

async def check_force_join(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Checks if the user has joined all required channels."""
    user_id = update.effective_user.id
    conn = sqlite3.connect(DB_FILE)
    conn.row_factory = sqlite3.Row
    c = conn.cursor()
    c.execute("SELECT * FROM channels")
    channels = [dict(row) for row in c.fetchall()]
    conn.close()

    if not channels:
        return True

    unjoined_channels = []
    for channel in channels:
        try:
            member = await context.bot.get_chat_member(chat_id=channel['id'], user_id=user_id)
            if member.status not in ['member', 'creator', 'administrator']:
                unjoined_channels.append(channel)
        except TelegramError as e:
            logger.error(f"Error checking channel {channel['id']}: {e}")
            unjoined_channels.append(channel)

    if unjoined_channels:
        keyboard = [[InlineKeyboardButton(f"Join {channel['title']}", url=channel['invite_link'])] for channel in unjoined_channels]
        reply_markup = InlineKeyboardMarkup(keyboard)
        message_text = "Please join the following channels to use the bot:"
        
        try:
            if update.callback_query:
                await update.callback_query.edit_message_text(message_text, reply_markup=reply_markup)
            else:
                await update.message.reply_text(message_text, reply_markup=reply_markup)
        except TelegramError:
            await context.bot.send_message(user_id, message_text, reply_markup=reply_markup)
        
        return False
    return True

async def show_main_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Displays the main bot menu."""
    keyboard = [
        [InlineKeyboardButton("💰 Deposit", callback_data='deposit'), InlineKeyboardButton("💳 Account", callback_data='account')],
        [InlineKeyboardButton("🛒 Buy Number", callback_data='buy_number:1')],
        [InlineKeyboardButton("🎁 Claim Bonus", callback_data='claim_bonus'), InlineKeyboardButton("📞 Support", url=SUPPORT_LINK)]
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)

    text = "Hello! Welcome to the OTP Bot. Please select an option:"
    
    if update.callback_query:
        await update.callback_query.edit_message_text(text, reply_markup=reply_markup)
    else:
        await update.message.reply_text(text, reply_markup=reply_markup)


# --- User-Facing Handlers ---

async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handles the /start command."""
    user_id = update.effective_user.id
    user = get_user(user_id)
    if user.get('is_banned'):
        return

    if get_setting('maintenance_mode') and not is_admin(user_id):
        await update.message.reply_text("Bot is currently under maintenance. Please try again later.")
        return

    if not await check_force_join(update, context):
        return

    # Add Admin Panel button if user is an admin
    keyboard = [
        [InlineKeyboardButton("💰 Deposit", callback_data='deposit'), InlineKeyboardButton("💳 Account", callback_data='account')],
        [InlineKeyboardButton("🛒 Buy Number", callback_data='buy_number:1')],
        [InlineKeyboardButton("🎁 Claim Bonus", callback_data='claim_bonus'), InlineKeyboardButton("📞 Support", url=SUPPORT_LINK)]
    ]
    if is_admin(user_id):
        keyboard.append([InlineKeyboardButton("⚙️ Admin Panel", callback_data='admin:main')])

    reply_markup = InlineKeyboardMarkup(keyboard)
    await update.message.reply_text("Hello! Welcome to the OTP Bot. Please select an option:", reply_markup=reply_markup)

async def handle_deposit(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Begins the deposit conversation by asking for the amount."""
    query = update.callback_query
    await query.answer()
    await query.edit_message_text("How much would you like to deposit? Please enter a number.")
    return GET_DEPOSIT_AMOUNT

async def handle_account(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Shows user's balance and purchased numbers."""
    query = update.callback_query
    await query.answer()
    user = get_user(query.from_user.id)
    text = f"Your Current Balance: ${user['balance']:.2f}\nTotal Purchased Numbers: {user['purchased_count']}"
    await query.edit_message_text(text)

async def get_deposit_amount(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Receives the deposit amount, then sends the QR code and instructions."""
    try:
        amount = float(update.message.text)
        if amount <= 0:
            raise ValueError
        context.user_data['deposit_amount'] = amount # Store the amount for later
        
        qr_filename = generate_qr(f"upi://pay?pa={UPI_ID}&am={amount}")
        
        keyboard = [[InlineKeyboardButton("✅ I Have Sent", callback_data='user:deposit:sent')]]
        reply_markup = InlineKeyboardMarkup(keyboard)
        caption = f"Please send exactly **${amount:.2f}** to UPI ID:\n`{UPI_ID}`\n\nOnce done, click 'I Have Sent' and upload your UTR and screenshot."
        
        await update.message.reply_photo(
            photo=open(qr_filename, 'rb'),
            caption=caption,
            parse_mode='Markdown',
            reply_markup=reply_markup
        )
        os.remove(qr_filename)
        return SET_DEPOSIT_UTR
    except ValueError:
        await update.message.reply_text("Invalid amount. Please enter a valid number.")
        return GET_DEPOSIT_AMOUNT

async def handle_buy_number_list(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Displays a paginated list of available numbers."""
    query = update.callback_query
    await query.answer()
    page = int(query.data.split(':')[1])
    all_numbers = get_available_numbers()
    paginated_numbers = paginate_list(all_numbers, page)
    
    if not paginated_numbers:
        await query.edit_message_text("No numbers are currently available.")
        return

    text = "Available Numbers:\n\n"
    keyboard = []
    for number in paginated_numbers:
        text += f"**Category:** {number['category']}\n**Price:** ${number['price']}\n**Country:** {number['country']}\n\n"
        keyboard.append([InlineKeyboardButton(f"Buy {number['number']}", callback_data=f"buy:{number['number_id']}")])

    nav_buttons = []
    if page > 1:
        nav_buttons.append(InlineKeyboardButton("⬅️ Prev", callback_data=f"buy_number:{page - 1}"))
    if page * 10 < len(all_numbers):
        nav_buttons.append(InlineKeyboardButton("➡️ Next", callback_data=f"buy_number:{page + 1}"))
    if nav_buttons:
        keyboard.append(nav_buttons)

    keyboard.append([InlineKeyboardButton("🔙 Back to Main Menu", callback_data='main_menu')])
    reply_markup = InlineKeyboardMarkup(keyboard)
    await query.edit_message_text(text, reply_markup=reply_markup, parse_mode='Markdown')

async def handle_buy_number_purchase(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handles the purchase of a number."""
    query = update.callback_query
    await query.answer()
    user_id = query.from_user.id
    number_id = query.data.split(':')[1]
    
    conn = sqlite3.connect(DB_FILE)
    conn.row_factory = sqlite3.Row
    c = conn.cursor()
    c.execute("SELECT * FROM numbers WHERE number_id = ? AND status = 'available'", (number_id,))
    number = c.fetchone()
    if not number:
        await query.edit_message_text("This number is no longer available.")
        conn.close()
        return
    
    user = get_user(user_id)
    if user['balance'] < number['price']:
        await query.edit_message_text("Insufficient balance. Please deposit funds.")
        conn.close()
        return
    
    user['balance'] -= number['price']
    user['purchased_count'] += 1
    save_user(user)
    
    c.execute("UPDATE numbers SET status = 'sold', buyer_id = ? WHERE number_id = ?", (user_id, number_id))
    conn.commit()
    conn.close()
    
    await query.edit_message_text(f"You have successfully purchased the number {number['number']}.\n\nPlease wait for the OTP...")
    
    admin_keyboard = [[InlineKeyboardButton("Reply OTP", callback_data=f"admin:reply_otp:{user_id}:{number['number_id']}")]]
    await context.bot.send_message(ADMIN_ID, f"New purchase from user `{user_id}` (@{query.from_user.username}):\n\nNumber: {number['number']}\nPrice: ${number['price']}\n\nPlease reply with the OTP.", reply_markup=InlineKeyboardMarkup(admin_keyboard), parse_mode='Markdown')

async def start_claim_coupon(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Begins the coupon claim conversation."""
    query = update.callback_query
    await query.answer()
    await query.edit_message_text("Enter your coupon code:")
    return CLAIM_COUPON

async def claim_coupon(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handles the coupon claim logic."""
    coupon_code = update.message.text.strip().upper()
    user_id = update.effective_user.id
    conn = sqlite3.connect(DB_FILE)
    conn.row_factory = sqlite3.Row
    c = conn.cursor()
    c.execute("SELECT * FROM coupons WHERE code = ?", (coupon_code,))
    coupon = c.fetchone()
    
    if coupon and coupon['used_count'] < coupon['usage_limit']:
        user = get_user(user_id)
        user['balance'] += coupon['value']
        save_user(user)
        
        c.execute("UPDATE coupons SET used_count = used_count + 1 WHERE code = ?", (coupon_code,))
        conn.commit()
        await update.message.reply_text(f"Coupon redeemed! You have received ${coupon['value']:.2f} to your account.")
    else:
        await update.message.reply_text("Invalid or expired coupon code.")
    
    conn.close()
    await show_main_menu(update, context)
    return ConversationHandler.END


# --- Admin Panel Handlers ---
async def admin_panel_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Admin panel entry point."""
    query = update.callback_query
    if query:
        await query.answer()
        user_id = query.from_user.id
    else:
        user_id = update.effective_user.id

    if not is_admin(user_id):
        if query:
            await query.edit_message_text("You are not an admin.")
        else:
            await update.message.reply_text("You are not an admin.")
        return

    keyboard = [
        [InlineKeyboardButton("➕ Add Number", callback_data='admin:add_number'), InlineKeyboardButton("✏️ Edit/Remove", callback_data='admin:edit_remove_number')],
        [InlineKeyboardButton("📊 Statistics", callback_data='admin:stats'), InlineKeyboardButton("📢 Broadcast", callback_data='admin:broadcast')],
        [InlineKeyboardButton("➕ Add/Remove Force Join", callback_data='admin:manage_channels')],
        [InlineKeyboardButton("🚫 Ban/Unban", callback_data='admin:ban_unban')],
        [InlineKeyboardButton("🎁 Create Coupon", callback_data='admin:create_coupon')],
        [InlineKeyboardButton("➕ Add/Remove Balance", callback_data='admin:manage_balance')],
        [InlineKeyboardButton("⚙️ Settings", callback_data='admin:settings')]
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)

    # Always send a new message instead of editing
    if query:
        await context.bot.send_message(user_id, "Admin Panel:", reply_markup=reply_markup)
    else:
        await update.message.reply_text("Admin Panel:", reply_markup=reply_markup)

async def handle_admin_panel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Routes to different admin panel sections based on button clicks."""
    query = update.callback_query
    await query.answer()
    user_id = query.from_user.id

    if not is_admin(user_id):
        return

    data = query.data.split(':')
    action = data[1]

    if action == 'main':
        await admin_panel_handler(update, context)
    elif action == 'stats':
        await show_stats(update, context)
    elif action == 'broadcast':
        await query.message.reply_text("What type of message would you like to broadcast?\n\nSend a TEXT message, or send a PHOTO/VIDEO with your caption. (You can add a button later.)")
        return BROADCAST_MESSAGE
    elif action == 'manage_channels':
        await manage_channels_menu(update, context)
    elif action == 'ban_unban':
        await ban_unban_menu(update, context)
    elif action == 'create_coupon':
        await query.edit_message_text("How many coupons to create?")
        context.user_data['state'] = CREATE_COUPON_COUNT
    elif action == 'manage_balance':
        await manage_balance_menu(update, context)
    elif action == 'settings':
        await show_settings_menu(update, context)
    elif action == 'deposit':
        # Admin Deposit Approval
        deposit_id = int(data[3])
        conn = sqlite3.connect(DB_FILE)
        c = conn.cursor()
        c.execute("SELECT user_id, utr, amount FROM deposits WHERE deposit_id = ?", (deposit_id,))
        deposit = c.fetchone()
        conn.close()

        if data[2] == 'accept':
            if deposit:
                user = get_user(deposit[0])
                bonus = get_setting('bonus_value')
                deposit_amount = deposit[2]
                user['balance'] += deposit_amount + (deposit_amount * bonus)
                save_user(user)

                # Confirm to the user
                await context.bot.send_message(deposit[0], f"Your deposit of ${deposit_amount:.2f} has been accepted! A bonus of {bonus*100}% was added. Your new balance is ${user['balance']:.2f}.")

                # Send a new confirmation message to the admin
                await context.bot.send_message(query.from_user.id, f"✅ The deposit for user `{deposit[0]}` has been accepted. Amount: ${deposit_amount:.2f}")
                
                # The original deposit message for the admin should be edited to show it was handled
                await query.edit_message_text(f"✅ Deposit Request Accepted.")

            else:
                await query.edit_message_text("Error: Deposit not found or already processed.")
        elif data[2] == 'decline':
            context.user_data['state'] = REJECT_DEPOSIT_REASON
            context.user_data['deposit_id'] = deposit_id
            
            # Confirm to the admin that the decline process has started
            await context.bot.send_message(query.from_user.id, "❌ Deposit decline process initiated. Please reply to this message with the reason.")

            # Edit the original message to show it's being handled
            await query.edit_message_text("❌ Deposit Request Declined. Awaiting reason.")
            return REJECT_DEPOSIT_REASON

async def show_stats(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Displays bot statistics for the admin."""
    query = update.callback_query
    await query.answer()
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    total_users = c.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    total_orders = c.execute("SELECT COUNT(*) FROM numbers WHERE status = 'sold'").fetchone()[0]
    total_deposits = c.execute("SELECT COUNT(*) FROM deposits WHERE status = 'accepted'").fetchone()[0]
    conn.close()
    text = f"📊 **Statistics**\n\nTotal Users: {total_users}\nTotal Orders: {total_orders}\nTotal Deposits: {total_deposits}"
    await query.edit_message_text(text, parse_mode='Markdown')

# --- Admin Panel Message Handlers ---
async def broadcast_to_all_users(context: ContextTypes.DEFAULT_TYPE, admin_id: int):
    """Sends the stored broadcast message to all users."""
    message_to_broadcast = context.user_data.get('broadcast_content')
    button_text = context.user_data.get('button_text')
    button_url = context.user_data.get('button_url')

    reply_markup = None
    if button_text and button_url:
        keyboard = [[InlineKeyboardButton(button_text, url=button_url)]]
        reply_markup = InlineKeyboardMarkup(keyboard)

    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("SELECT id FROM users WHERE is_banned = FALSE")
    users = c.fetchall()
    conn.close()

    sent_count = 0
    failed_count = 0
    for user in users:
        user_id = user[0]
        try:
            if message_to_broadcast.text:
                await context.bot.send_message(chat_id=user_id, text=message_to_broadcast.text, reply_markup=reply_markup, parse_mode='Markdown')
            elif message_to_broadcast.photo:
                await context.bot.send_photo(chat_id=user_id, photo=message_to_broadcast.photo[-1].file_id, caption=message_to_broadcast.caption, reply_markup=reply_markup, parse_mode='Markdown')
            elif message_to_broadcast.video:
                await context.bot.send_video(chat_id=user_id, video=message_to_broadcast.video.file_id, caption=message_to_broadcast.caption, reply_markup=reply_markup, parse_mode='Markdown')
            sent_count += 1
            time.sleep(0.1)  # Avoid hitting rate limits
        except TelegramError as e:
            logger.error(f"Failed to send broadcast to {user_id}: {e}")
            failed_count += 1
            continue

    await context.bot.send_message(admin_id, f"Broadcast complete.\n\nSent: {sent_count}\nFailed: {failed_count}")

async def received_broadcast_content(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Receives the broadcast content and asks about adding a button."""
    context.user_data['broadcast_content'] = update.message

    keyboard = [
        [InlineKeyboardButton("Yes", callback_data="broadcast_button_yes")],
        [InlineKeyboardButton("No", callback_data="broadcast_button_no")]
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)

    await update.message.reply_text("Do you want to add an inline button to this message?", reply_markup=reply_markup)
    return BROADCAST_BUTTON_CHOICE

async def handle_button_choice(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handles the admin's choice to add a button or not."""
    query = update.callback_query
    await query.answer()

    if query.data == 'broadcast_button_no':
        await query.edit_message_text("Sending broadcast without a button...")
        await broadcast_to_all_users(context, query.from_user.id)
        context.user_data.clear()
        return ConversationHandler.END
    elif query.data == 'broadcast_button_yes':
        await query.edit_message_text("Please send the text for the button.")
        return ASK_FOR_BUTTON_TEXT

async def get_button_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Gets the button text and asks for the URL."""
    context.user_data['button_text'] = update.message.text
    await update.message.reply_text("Great. Now, please send the URL for the button.")
    return ASK_FOR_BUTTON_URL

async def get_button_url_and_broadcast(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Gets the button URL, sends the broadcast, and ends the conversation."""
    context.user_data['button_url'] = update.message.text
    await update.message.reply_text("Button saved. Sending broadcast...")
    await broadcast_to_all_users(context, update.effective_user.id)
    context.user_data.clear()
    return ConversationHandler.END

async def reply_otp_to_user(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Forwards the OTP to the correct user."""
    if not is_admin(update.effective_user.id): return ConversationHandler.END
    buyer_id = context.user_data.get('buyer_id')
    otp = update.message.text
    try:
        await context.bot.send_message(chat_id=buyer_id, text=f"Your OTP is: `{otp}`")
        await update.message.reply_text("OTP sent successfully to the user.")
    except TelegramError as e:
        await update.message.reply_text(f"Failed to send OTP to user. Error: {e.message}")
    
    return ConversationHandler.END

# --- Admin: Ban/Unban Functions ---
async def ban_unban_menu(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Shows the ban/unban menu."""
    query = update.callback_query
    await query.answer()
    keyboard = [
        [InlineKeyboardButton("🚫 Ban User", callback_data='admin:ban_user'), InlineKeyboardButton("✅ Unban User", callback_data='admin:unban_user')],
        [InlineKeyboardButton("🔙 Back to Admin", callback_data='admin:main')]
    ]
    await query.edit_message_text("Ban/Unban Users:", reply_markup=InlineKeyboardMarkup(keyboard))

async def start_ban_user(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Begins the ban user conversation."""
    query = update.callback_query
    await query.answer()
    await query.edit_message_text("Please reply with the User ID to ban.")
    return BAN_USER_ID

async def ban_user(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Bans a user by ID."""
    try:
        user_id_to_ban = int(update.message.text)
        conn = sqlite3.connect(DB_FILE)
        c = conn.cursor()
        c.execute("UPDATE users SET is_banned = TRUE WHERE id = ?", (user_id_to_ban,))
        conn.commit()
        conn.close()
        await update.message.reply_text(f"User {user_id_to_ban} has been banned.")
    except ValueError:
        await update.message.reply_text("Invalid User ID. Please enter a number.")
    return ConversationHandler.END

async def start_unban_user(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Begins the unban user conversation."""
    query = update.callback_query
    await query.answer()
    await query.edit_message_text("Please reply with the User ID to unban.")
    return UNBAN_USER_ID

async def unban_user(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Unbans a user by ID."""
    try:
        user_id_to_unban = int(update.message.text)
        conn = sqlite3.connect(DB_FILE)
        c = conn.cursor()
        c.execute("UPDATE users SET is_banned = FALSE WHERE id = ?", (user_id_to_unban,))
        conn.commit()
        conn.close()
        await update.message.reply_text(f"User {user_id_to_unban} has been unbanned.")
    except ValueError:
        await update.message.reply_text("Invalid User ID. Please enter a number.")
    return ConversationHandler.END

# --- Admin: Manage Balance Functions ---
async def manage_balance_menu(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Shows the manage balance menu."""
    query = update.callback_query
    await query.answer()
    keyboard = [
        [InlineKeyboardButton("➕ Add Balance", callback_data='admin:add_balance'), InlineKeyboardButton("➖ Remove Balance", callback_data='admin:remove_balance')],
        [InlineKeyboardButton("🔙 Back to Admin", callback_data='admin:main')]
    ]
    await query.edit_message_text("Manage User Balance:", reply_markup=InlineKeyboardMarkup(keyboard))

async def start_add_balance(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Begins adding balance to a user."""
    query = update.callback_query
    await query.answer()
    await query.edit_message_text("Please reply with the User ID to add balance to.")
    return ADD_BALANCE_USER_ID

async def get_add_balance_user_id(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Gets the user ID and asks for the amount."""
    try:
        user_id = int(update.message.text)
        user = get_user(user_id)
        context.user_data['target_user_id'] = user_id
        await update.message.reply_text(f"User found: {user_id}. Current balance: ${user['balance']:.2f}. Please enter the amount to add:")
        return ADD_BALANCE_AMOUNT
    except ValueError:
        await update.message.reply_text("Invalid User ID. Please enter a number.")
        return ADD_BALANCE_USER_ID

async def add_balance_amount(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Adds the balance to the user."""
    try:
        amount = float(update.message.text)
        user_id = context.user_data.get('target_user_id')
        user = get_user(user_id)
        user['balance'] += amount
        save_user(user)
        await update.message.reply_text(f"Successfully added ${amount:.2f} to user {user_id}. New balance: ${user['balance']:.2f}.")
        return ConversationHandler.END
    except (ValueError, TypeError):
        await update.message.reply_text("Invalid amount. Please enter a number.")
        return ADD_BALANCE_AMOUNT

async def start_remove_balance(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Begins removing balance from a user."""
    query = update.callback_query
    await query.answer()
    await query.edit_message_text("Please reply with the User ID to remove balance from.")
    return REMOVE_BALANCE_USER_ID

async def get_remove_balance_user_id(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Gets the user ID and asks for the amount to remove."""
    try:
        user_id = int(update.message.text)
        user = get_user(user_id)
        context.user_data['target_user_id'] = user_id
        await update.message.reply_text(f"User found: {user_id}. Current balance: ${user['balance']:.2f}. Please enter the amount to remove:")
        return REMOVE_BALANCE_AMOUNT
    except ValueError:
        await update.message.reply_text("Invalid User ID. Please enter a number.")
        return REMOVE_BALANCE_USER_ID

async def remove_balance_amount(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Removes the balance from the user."""
    try:
        amount = float(update.message.text)
        user_id = context.user_data.get('target_user_id')
        user = get_user(user_id)
        user['balance'] -= amount
        save_user(user)
        await update.message.reply_text(f"Successfully removed ${amount:.2f} from user {user_id}. New balance: ${user['balance']:.2f}.")
        return ConversationHandler.END
    except (ValueError, TypeError):
        await update.message.reply_text("Invalid amount. Please enter a number.")
        return REMOVE_BALANCE_AMOUNT

# --- Admin: Settings Functions ---
async def show_settings_menu(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Shows the bot settings menu."""
    query = update.callback_query
    await query.answer()
    maintenance_mode = get_setting('maintenance_mode')
    bonus_value = get_setting('bonus_value')
    keyboard = [
        [InlineKeyboardButton(f"Toggle Maintenance Mode ({'ON' if maintenance_mode else 'OFF'})", callback_data=f"admin:settings:toggle_maintenance")],
        [InlineKeyboardButton(f"Set Bonus ({bonus_value})", callback_data="admin:settings:set_bonus")],
        [InlineKeyboardButton("🔙 Back to Admin", callback_data='admin:main')]
    ]
    await query.edit_message_text("Bot Settings:", reply_markup=InlineKeyboardMarkup(keyboard))

async def handle_settings(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handles settings button clicks."""
    query = update.callback_query
    await query.answer()
    action = query.data.split(':')[2]

    if action == 'toggle_maintenance':
        current_mode = get_setting('maintenance_mode')
        set_setting('maintenance_mode', not current_mode)
        await query.edit_message_text(f"Maintenance mode is now {'ON' if not current_mode else 'OFF'}.")
        await show_settings_menu(update, context)
    elif action == 'set_bonus':
        await query.edit_message_text("Please reply with the new bonus value (e.g., 0.25 for 25%).")
        return SET_BONUS_VALUE
    return ConversationHandler.END

async def set_bonus_value(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Sets the new bonus value."""
    try:
        bonus = float(update.message.text)
        if 0.1 <= bonus <= 0.32:
            set_setting('bonus_value', bonus)
            await update.message.reply_text(f"Bonus value has been set to {bonus}.")
        else:
            await update.message.reply_text("Invalid bonus value. Please enter a number between 0.1 and 0.32.")
    except ValueError:
        await update.message.reply_text("Invalid input. Please enter a number.")
    return ConversationHandler.END

# --- Message and Conversation Handlers ---

async def handle_deposit_utr(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handles the UTR and screenshot submission."""
    user_id = update.effective_user.id
    if update.message.photo and update.message.caption:
        utr = update.message.caption
        photo_file_id = update.message.photo[-1].file_id
        
        conn = sqlite3.connect(DB_FILE)
        c = conn.cursor()
        deposit_amount = context.user_data.get('deposit_amount', 0)
        c.execute("INSERT INTO deposits (user_id, utr, photo_id, status, timestamp, amount) VALUES (?, ?, ?, ?, ?, ?)",
                  (user_id, utr, photo_file_id, 'pending', time.time(), deposit_amount))
        deposit_id = c.lastrowid
        conn.commit()
        conn.close()

        admin_keyboard = [
            [InlineKeyboardButton("✅ Accept", callback_data=f"admin:deposit:accept:{deposit_id}"),
             InlineKeyboardButton("❌ Decline", callback_data=f"admin:deposit:decline:{deposit_id}")]
        ]
        
        await update.message.reply_text("Your deposit information has been sent for admin review. You will be notified shortly.")
        await context.bot.send_photo(
            chat_id=ADMIN_ID,
            photo=photo_file_id,
            caption=f"**New Deposit Pending**\n\nUser ID: `{user_id}`\nUTR: `{utr}`",
            parse_mode='Markdown',
            reply_markup=InlineKeyboardMarkup(admin_keyboard)
        )
        return ConversationHandler.END
    else:
        await update.message.reply_text("Please send a single message with both the UTR in the caption and a payment screenshot.")
        return SET_DEPOSIT_UTR

async def start_add_number_conv(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Starts the add number conversation."""
    query = update.callback_query
    await query.answer()
    await query.edit_message_text("Please enter the number category (e.g., WhatsApp, Telegram):")
    return ADD_NUMBER_CATEGORY

async def add_number_category(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handles the first step of adding a new number."""
    context.user_data['category'] = update.message.text
    await update.message.reply_text("Enter the number:")
    return ADD_NUMBER_NUMBER
    
async def add_number_number(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handles the number entry."""
    context.user_data['number'] = update.message.text
    await update.message.reply_text("Enter the price (e.g., 5.00):")
    return ADD_NUMBER_PRICE
    
async def add_number_price(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handles the price entry."""
    try:
        price = float(update.message.text)
        context.user_data['price'] = price
        await update.message.reply_text("Enter the country:")
        return ADD_NUMBER_COUNTRY
    except ValueError:
        await update.message.reply_text("Invalid price. Please enter a number.")
        return ADD_NUMBER_PRICE
        
async def add_number_country(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handles the country entry."""
    context.user_data['country'] = update.message.text
    await update.message.reply_text("Enter any additional details:")
    return ADD_NUMBER_DETAILS
    
async def add_number_details(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handles the details entry and saves the number."""
    details = update.message.text
    user_data = context.user_data
    number_id = generate_random_code(12)
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("INSERT INTO numbers (number_id, category, number, price, country, details, status) VALUES (?, ?, ?, ?, ?, ?, ?)",
              (number_id, user_data['category'], user_data['number'], user_data['price'], user_data['country'], details, 'available'))
    conn.commit()
    conn.close()
    await update.message.reply_text("Number added successfully.")
    return ConversationHandler.END

async def start_create_coupon_conv(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Starts the create coupon conversation."""
    query = update.callback_query
    await query.answer()
    await query.edit_message_text("How many coupons to create?")
    return CREATE_COUPON_COUNT

async def create_coupon_count(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handles the coupon count entry."""
    try:
        count = int(update.message.text)
        if count <= 0: raise ValueError
        context.user_data['coupon_count'] = count
        await update.message.reply_text("Enter the value for each coupon:")
        return CREATE_COUPON_VALUE
    except ValueError:
        await update.message.reply_text("Invalid number. Please enter a valid number of coupons.")
        return CREATE_COUPON_COUNT

async def start_deposit_utr_conv(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Starts the deposit UTR conversation."""
    query = update.callback_query
    await query.answer()
    await update.callback_query.message.reply_text("Please reply to this message with your UTR and a screenshot of the payment.")
    return SET_DEPOSIT_UTR

async def start_broadcast_conv(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Starts the broadcast conversation."""
    query = update.callback_query
    await query.answer()
    await query.edit_message_text("What type of message would you like to broadcast?\n\nSend a **TEXT** message, or send a **PHOTO/VIDEO** with your caption. (You can add a button later.)")
    return BROADCAST_MESSAGE

async def create_coupon_value(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handles the coupon value and creates coupons."""
    try:
        value = float(update.message.text)
        count = context.user_data['coupon_count']
        conn = sqlite3.connect(DB_FILE)
        c = conn.cursor()
        for _ in range(count):
            code = generate_random_code(10)
            c.execute("INSERT INTO coupons (code, value, usage_limit) VALUES (?, ?, ?)", (code, value, 1))
        conn.commit()
        conn.close()
        await update.message.reply_text(f"Successfully created {count} coupons, each worth ${value:.2f}.")
        return ConversationHandler.END
    except ValueError:
        await update.message.reply_text("Invalid value. Please enter a number.")
        return CREATE_COUPON_VALUE

async def start_reply_otp_conv(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Starts the OTP reply conversation."""
    query = update.callback_query
    await query.answer()
    buyer_id, number_id = query.data.split(':')[2], query.data.split(':')[3]
    context.user_data['buyer_id'] = buyer_id
    context.user_data['number_id'] = number_id
    await query.edit_message_text("Please reply to this message with the OTP to send to the user.")
    return REPLY_OTP_TO_USER

async def reject_deposit_reason(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handles the reason for a rejected deposit."""
    deposit_id = context.user_data.get('deposit_id')
    reason = update.message.text
    
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("UPDATE deposits SET status = 'rejected' WHERE deposit_id = ?", (deposit_id,))
    c.execute("SELECT user_id FROM deposits WHERE deposit_id = ?", (deposit_id,))
    user_id = c.fetchone()[0]
    conn.commit()
    conn.close()

    try:
        await context.bot.send_message(user_id, f"Your deposit has been rejected.\nReason: {reason}")
        await update.message.reply_text("Deposit rejected and user notified.")
    except TelegramError:
        await update.message.reply_text("Failed to notify user. Deposit rejected.")

    return ConversationHandler.END

# --- Main Function to Run the Bot ---
def main():
    """Starts the bot using long polling."""
    setup_database()
    application = ApplicationBuilder().token(TOKEN).build()

    # Conversation Handlers
    deposit_conv_handler = ConversationHandler(
        entry_points=[CallbackQueryHandler(handle_deposit, pattern=r'^deposit$')],
        states={
            GET_DEPOSIT_AMOUNT: [MessageHandler(filters.TEXT & ~filters.COMMAND, get_deposit_amount)],
            SET_DEPOSIT_UTR: [MessageHandler(filters.PHOTO & filters.CAPTION, handle_deposit_utr)],
        },
        fallbacks=[CommandHandler('cancel', start_command)],
    )

    add_number_conv_handler = ConversationHandler(
        entry_points=[CallbackQueryHandler(start_add_number_conv, pattern=r'^admin:add_number$')],
        states={
            ADD_NUMBER_CATEGORY: [MessageHandler(filters.TEXT & ~filters.COMMAND, add_number_category)],
            ADD_NUMBER_NUMBER: [MessageHandler(filters.TEXT & ~filters.COMMAND, add_number_number)],
            ADD_NUMBER_PRICE: [MessageHandler(filters.TEXT & ~filters.COMMAND, add_number_price)],
            ADD_NUMBER_COUNTRY: [MessageHandler(filters.TEXT & ~filters.COMMAND, add_number_country)],
            ADD_NUMBER_DETAILS: [MessageHandler(filters.TEXT & ~filters.COMMAND, add_number_details)],
        },
        fallbacks=[CommandHandler('cancel', admin_panel_handler)],
    )

    broadcast_conv_handler = ConversationHandler(
        entry_points=[CallbackQueryHandler(start_broadcast_conv, pattern=r'^admin:broadcast$')],
        states={
            BROADCAST_MESSAGE: [MessageHandler(filters.TEXT | filters.PHOTO | filters.VIDEO & ~filters.COMMAND, received_broadcast_content)],
            BROADCAST_BUTTON_CHOICE: [CallbackQueryHandler(handle_button_choice, pattern=r'^broadcast_button_(yes|no)$')],
            ASK_FOR_BUTTON_TEXT: [MessageHandler(filters.TEXT & ~filters.COMMAND, get_button_text)],
            ASK_FOR_BUTTON_URL: [MessageHandler(filters.TEXT & ~filters.COMMAND, get_button_url_and_broadcast)],
        },
        fallbacks=[CommandHandler('cancel', admin_panel_handler)],
        per_message=False
    )

    # Admin actions that require a conversation
    admin_conv_handlers = [
        ConversationHandler(entry_points=[CallbackQueryHandler(start_ban_user, pattern=r'^admin:ban_user$')],
                            states={BAN_USER_ID: [MessageHandler(filters.TEXT & ~filters.COMMAND, ban_user)]}, fallbacks=[CommandHandler('cancel', admin_panel_handler)]),
        ConversationHandler(entry_points=[CallbackQueryHandler(start_unban_user, pattern=r'^admin:unban_user$')],
                            states={UNBAN_USER_ID: [MessageHandler(filters.TEXT & ~filters.COMMAND, unban_user)]}, fallbacks=[CommandHandler('cancel', admin_panel_handler)]),
        ConversationHandler(entry_points=[CallbackQueryHandler(start_add_balance, pattern=r'^admin:add_balance$')],
                            states={
                                ADD_BALANCE_USER_ID: [MessageHandler(filters.TEXT & ~filters.COMMAND, get_add_balance_user_id)],
                                ADD_BALANCE_AMOUNT: [MessageHandler(filters.TEXT & ~filters.COMMAND, add_balance_amount)]
                            }, fallbacks=[CommandHandler('cancel', admin_panel_handler)]),
        ConversationHandler(entry_points=[CallbackQueryHandler(start_remove_balance, pattern=r'^admin:remove_balance$')],
                            states={
                                REMOVE_BALANCE_USER_ID: [MessageHandler(filters.TEXT & ~filters.COMMAND, get_remove_balance_user_id)],
                                REMOVE_BALANCE_AMOUNT: [MessageHandler(filters.TEXT & ~filters.COMMAND, remove_balance_amount)]
                            }, fallbacks=[CommandHandler('cancel', admin_panel_handler)]),
        ConversationHandler(entry_points=[CallbackQueryHandler(handle_settings, pattern=r'^admin:settings:set_bonus$')],
                            states={SET_BONUS_VALUE: [MessageHandler(filters.TEXT & ~filters.COMMAND, set_bonus_value)]}, fallbacks=[CommandHandler('cancel', admin_panel_handler)]),
        ConversationHandler(entry_points=[CallbackQueryHandler(start_reply_otp_conv, pattern=r'^admin:reply_otp')],
                            states={REPLY_OTP_TO_USER: [MessageHandler(filters.TEXT & ~filters.COMMAND, reply_otp_to_user)]}, fallbacks=[CommandHandler('cancel', admin_panel_handler)]),
        ConversationHandler(entry_points=[CallbackQueryHandler(handle_admin_panel, pattern=r'^admin:deposit:decline')],
                            states={REJECT_DEPOSIT_REASON: [MessageHandler(filters.TEXT & ~filters.COMMAND, reject_deposit_reason)]}, fallbacks=[CommandHandler('cancel', admin_panel_handler)]),
        ConversationHandler(entry_points=[CallbackQueryHandler(start_create_coupon_conv, pattern=r'^admin:create_coupon$')],
                            states={
                                CREATE_COUPON_COUNT: [MessageHandler(filters.TEXT & ~filters.COMMAND, create_coupon_count)],
                                CREATE_COUPON_VALUE: [MessageHandler(filters.TEXT & ~filters.COMMAND, create_coupon_value)],
                            }, fallbacks=[CommandHandler('cancel', admin_panel_handler)]),
        
        ConversationHandler(entry_points=[CallbackQueryHandler(start_claim_coupon, pattern=r'^claim_bonus$')],
                            states={CLAIM_COUPON: [MessageHandler(filters.TEXT & ~filters.COMMAND, claim_coupon)]}, fallbacks=[CommandHandler('cancel', start_command)])
    ]
    
    # Add all handlers to the application
    application.add_handler(CommandHandler("start", start_command))
    application.add_handler(CommandHandler("admin", admin_panel_handler))

    application.add_handler(CallbackQueryHandler(handle_account, pattern=r'^account$'))
    application.add_handler(CallbackQueryHandler(handle_buy_number_list, pattern=r'^buy_number:\d+$'))
    application.add_handler(CallbackQueryHandler(handle_buy_number_purchase, pattern=r'^buy:'))
    application.add_handler(CallbackQueryHandler(show_main_menu, pattern=r'^main_menu$'))
    application.add_handler(CallbackQueryHandler(handle_settings, pattern=r'^admin:settings:'))
    application.add_handler(CallbackQueryHandler(handle_admin_panel, pattern=r'^admin:'))

    application.add_handler(deposit_conv_handler)
    application.add_handler(add_number_conv_handler)
    application.add_handler(broadcast_conv_handler)
    for handler in admin_conv_handlers:
        application.add_handler(handler)

    logger.info("Starting bot...")
    application.run_polling()
    logger.info("Bot stopped.")

if __name__ == '__main__':
    main()
