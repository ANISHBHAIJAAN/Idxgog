import os
import time
import asyncio
import shutil
from telegram import Update, Document
from telegram.ext import ApplicationBuilder, MessageHandler, ContextTypes, filters, CommandHandler

# ========== CONFIG ==========
BOT_TOKEN = "7494438232:AAE2MuN7BJDK7Z69tTyMG5D6Dz923GsLvXU"  # ⚠️ প্রোডাকশনে .env ব্যবহার করো
GROUP_IDS = [-1002452745360, -1002753284196]
BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# Dynamically detect subfinder binary location
SUBFINDER_PATH = os.path.expanduser("~/go/bin/subfinder")
if not SUBFINDER_PATH:
    raise FileNotFoundError("❌ subfinder binary not found in system PATH.")
else:
    print(f"✅ subfinder found at: {SUBFINDER_PATH}")

TEMP_DIR = os.path.join(BASE_DIR, "temp")
FINAL_DIR = os.path.join(BASE_DIR, "output")
MAX_CONCURRENT = 200
NUM_PARALLEL_PROCESSES = 8
CHUNK_SIZE = 5 * 1024 * 1024  # 5MB
SEND_CHUNK_SIZE = 10 * 1024 * 1024  # 10MB
# =============================

running_jobs = {}
bot_active = True

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("🔥 𝗔𝗡𝗜𝗦𝗛 𝗣𝗔𝗜𝗗 𝗦𝗘𝗥𝗩𝗘𝗥 🔥")
    await update.message.reply_text("🚀 Taiyar hoon! Ek .txt file bhejo Anish jaan baki sab pagla !")

async def toggle_bot(update: Update, context: ContextTypes.DEFAULT_TYPE):
    global bot_active

    if not update.message or not update.message.text:
        return  # কোনো বার্তা নেই

    message = update.message.text.lower().strip()

    if "sumaiya chup ho jao" in message:
        bot_active = False
        await update.message.reply_text("🤐 Sumaiya is now silent.")
    elif "sumaiya chalu ho jao" in message:
        bot_active = True
        await update.message.reply_text("😄 Sumaiya is back online!")

async def handle_txt(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not bot_active:
        await update.message.reply_text("🤖 Bot is currently paused.")
        return

    document: Document = update.message.document
    if not document.file_name.endswith(".txt"):
        await update.message.reply_text("❗ Sirf .txt file bhejo!")
        return

    os.makedirs(TEMP_DIR, exist_ok=True)
    os.makedirs(FINAL_DIR, exist_ok=True)

    base_name = os.path.splitext(document.file_name)[0]
    file_path = os.path.join(TEMP_DIR, document.file_name)

    telegram_file = await document.get_file()
    await telegram_file.download_to_drive(custom_path=file_path)

    part_files = []
    part_count = 1
    current_size = 0
    part_lines = []

    with open(file_path, "r") as original:
        for line in original:
            current_size += len(line.encode())
            part_lines.append(line)
            if current_size >= CHUNK_SIZE:
                part_name = os.path.join(TEMP_DIR, f"{base_name}_part{part_count}.txt")
                with open(part_name, "w") as part_file:
                    part_file.writelines(part_lines)
                part_files.append(part_name)
                part_lines = []
                current_size = 0
                part_count += 1

    if part_lines:
        part_name = os.path.join(TEMP_DIR, f"{base_name}_part{part_count}.txt")
        with open(part_name, "w") as part_file:
            part_file.writelines(part_lines)
        part_files.append(part_name)

    await update.message.reply_text(f"✅ File split into {len(part_files)} parts.")

    for idx, part_path in enumerate(part_files, 1):
        await update.message.reply_text(f"⚙️ Processing Part {idx}...")
        new_filename = os.path.basename(part_path).replace(".txt", "_subdomains.txt")
        job_id = f"{update.message.chat_id}_{time.time()}_{idx}"
        running_jobs[job_id] = {"total": 0, "done": 0, "results": {}}
        asyncio.create_task(process_domains(job_id, update, context, part_path, new_filename, file_path))

async def run_subfinder(domain, sem, job_id, update):
    async with sem:
        while True:
            try:
                process = await asyncio.create_subprocess_exec(
                    SUBFINDER_PATH, "-d", domain,
                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
                stdout, stderr = await process.communicate()
                if process.returncode != 0:
                    raise Exception(stderr.decode().strip())
                subs = stdout.decode().strip().splitlines()
                running_jobs[job_id]["results"][domain] = subs
                break
            except Exception as e:
                await update.message.reply_text(f"🔁 {domain} failed, retrying... Error: {str(e)}")
                await asyncio.sleep(3)
        running_jobs[job_id]["done"] += 1

async def process_domains(job_id, update, context, file_path, new_filename, original_input_file):
    start_time = time.time()
    progress_msg = await update.message.reply_text("🧠 Processing started...🔥")

    with open(file_path, "r") as f:
        domains = [d.strip() for d in f if d.strip()]

    running_jobs[job_id]["total"] = len(domains)
    sem = asyncio.Semaphore(MAX_CONCURRENT)

    domain_batches = [domains[i::NUM_PARALLEL_PROCESSES] for i in range(NUM_PARALLEL_PROCESSES)]
    tasks = [run_subfinder(domain, sem, job_id, update) for batch in domain_batches for domain in batch]

    async def update_progress():
        bar_length = 20
        while running_jobs[job_id]["done"] < running_jobs[job_id]["total"]:
            await asyncio.sleep(8)
            done = running_jobs[job_id]["done"]
            total = running_jobs[job_id]["total"]
            percent = int((done / total) * 100) if total else 0
            blocks = int(percent / 5)
            progress_bar = "█" * blocks + "░" * (bar_length - blocks)
            msg = f"👮 Progress\n`[{progress_bar}]` {percent}%\n📄 {done}/{total}"
            try:
                await progress_msg.edit_text(msg, parse_mode='Markdown')
            except Exception:
                pass

    await asyncio.gather(update_progress(), *tasks)

    # Save results
    output_file_path = os.path.join(FINAL_DIR, new_filename)
    with open(output_file_path, "w") as out:
        for domain, subs in running_jobs[job_id]["results"].items():
            out.write("\n".join(subs) + "\n")

    await update.message.reply_text("✅ Done! Sending file in chunks...")

    def split_output_file(filepath):
        chunks = []
        with open(filepath, "rb") as f:
            while True:
                data = f.read(SEND_CHUNK_SIZE)
                if not data:
                    break
                chunks.append(data)
        return chunks

    chunks = split_output_file(output_file_path)
    for i, chunk in enumerate(chunks, 1):
        temp_chunk_path = os.path.join(FINAL_DIR, f"{new_filename}_part{i}.txt")
        with open(temp_chunk_path, "wb") as f:
            f.write(chunk)
        for group_id in GROUP_IDS:
            try:
                await context.bot.send_document(
                    chat_id=group_id,
                    document=open(temp_chunk_path, "rb"),
                    filename=f"{new_filename}_part{i}.txt",
                    caption=f"📦 Part {i}/{len(chunks)}",
                    parse_mode='Markdown')
            except Exception as e:
                await update.message.reply_text(f"⚠️ Error sending part {i}: {str(e)}")
        # 📌 চাঙ্ক ফাইল ডিলিট
        try:
            os.remove(temp_chunk_path)
        except Exception as e:
            print(f"⚠️ Could not delete chunk file: {e}")

    # 📌 মূল আউটপুট ফাইল ডিলিট
    try:
        os.remove(output_file_path)
    except Exception as e:
        print(f"⚠️ Could not delete output file: {e}")

    # 📌 ইনপুট ফাইল ডিলিট
    try:
        os.remove(file_path)
    except Exception as e:
        print(f"⚠️ Could not delete part file: {e}")
    try:
        os.remove(original_input_file)
    except Exception as e:
        print(f"⚠️ Could not delete original input file: {e}")

    del running_jobs[job_id]

# ================== KEEP-ALIVE SERVER ==================
from aiohttp import web

def run_keep_alive():
    import asyncio

    async def keep_alive(request):
        return web.Response(text="Bot is alive ✅")

    async def start_server():
        app = web.Application()
        app.add_routes([web.get('/', keep_alive)])
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, '0.0.0.0', int(os.environ.get("PORT", 8080)))
        await site.start()
        print("✅ Keep-alive server running on port", os.environ.get("PORT", 8080))
        while True:
            await asyncio.sleep(3600)

    # Create new event loop for this thread
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    loop.run_until_complete(start_server())
# ========================================================

def main():
    # Start keep-alive server in background
    import threading
    threading.Thread(target=run_keep_alive, daemon=True).start()

    app = ApplicationBuilder().token(BOT_TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(MessageHandler(filters.Document.ALL, handle_txt))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, toggle_bot))
    app.run_polling()

if __name__ == "__main__":
    main()