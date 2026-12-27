import os
import discord
from discord.ext import commands
from threading import Thread
from flask import Flask
import asyncio

app = Flask("")

TEST_GUILD_ID = 1542198719339040830


@app.route("/")
def home(): return "Bot is active! create by @Kazut0_"
def run_web():
    port = int(os.environ.get("PORT", 8080))
    app.run(host="0.0.0.0", port=port)
Thread(target=run_web, daemon=True).start()

intents = discord.Intents.default()
bot = commands.Bot(command_prefix=[], intents=intents)

@bot.event
async def on_ready():
    print(f"Logged in as {bot.user.name} (ID: {bot.user.id})", flush=True)

    try:
        # 全サーバーに登録
        synced = await bot.tree.sync()

        print(f"Synced {len(synced)} global command(s)", flush=True)
        for command in synced:
            print(f"  /{command.name}", flush=True)

        # 以前サーバー個別に登録した分を削除(二重表示の防止)
        guild = discord.Object(id=TEST_GUILD_ID)
        bot.tree.clear_commands(guild=guild)
        await bot.tree.sync(guild=guild)

    except Exception as e:
        print(
            f"Failed to sync commands: {type(e).__name__}: {e}", flush=True)


async def main():

    extensions = [
        "cogs.ping",
        "cogs.permission",
        "cogs.permission_sync",
        "cogs.role_message",
        "cogs.status",
        "cogs.honey"
    ]

    # 読み込み
    for extension in extensions:
        print(f"Loading: {extension}", flush=True)

        try:
            await asyncio.wait_for(bot.load_extension(extension), timeout=10)

            print(f"{extension} loaded successfully", flush=True)

        except asyncio.TimeoutError:
            print(f"ERROR: {extension} load timed out!", flush=True)
            raise

        except Exception as e:
            print(f"ERROR loading {extension}: {type(e).__name__}: {e}", flush=True)
            raise
    #コマンド登録
    for command in bot.tree.get_commands():
        print(f"/{command.name}", flush=True)

        if hasattr(command, "commands"):
            for subcommand in command.commands: 
                print(f"  /{command.name} {subcommand.name}", flush=True)

    await bot.start(os.getenv("DISCORD_TOKEN"))


asyncio.run(main())
