import asyncio
import time

import discord
from discord.ext import commands
from discord import app_commands


WARNING_TEXT = (
    "ここにメッセージを送信しないでください。"
    "送信した場合、荒らしとみなされキックされます。"
)


def build_view(count: int) -> discord.ui.View:
    """キック人数を表示するだけのボタン(押せない)"""

    view = discord.ui.View(timeout=None)
    view.add_item(
        discord.ui.Button(
            label=f"Kicked: {count}",
            style=discord.ButtonStyle.danger,
            disabled=True
        )
    )
    return view


def find_honeypot(config: dict, channel_id: int):

    for honeypot in config.get("honeypots", []):

        if honeypot.get("channel_id") == channel_id:
            return honeypot

    return None


class Honey(commands.Cog):

    honey = app_commands.Group(
        name="honey",
        description="書き込んだ人をキックするチャンネルを管理します"
    )

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        # guild_id -> 罠チャンネルのID一覧
        # (メッセージのたびに設定を読み込まないためのキャッシュ)
        self.channels: dict[int, set[int]] = {}
        # 連投で二重にキック・カウントしないための記録
        self.recent: dict[tuple[int, int], float] = {}
        # 設定の読み書きが重ならないようにする
        self.lock = asyncio.Lock()

    # ============================================================
    # Config
    # ============================================================

    def get_permission_manager(self):

        manager = self.bot.get_cog("PermissionManager")

        if manager is None:
            raise RuntimeError("PermissionManager is not loaded.")

        return manager

    async def save_config(self, guild: discord.Guild, config: dict):

        manager = self.get_permission_manager()
        channel = await manager.get_config_channel(guild)
        await manager.save_config(guild, channel, config)

    def update_cache(self, guild_id: int, config: dict):

        self.channels[guild_id] = {
            honeypot["channel_id"]
            for honeypot in config.get("honeypots", [])
        }

    async def get_honey_channels(self, guild: discord.Guild) -> set[int]:

        if guild.id not in self.channels:

            async with self.lock:

                if guild.id not in self.channels:
                    manager = self.get_permission_manager()
                    config = await manager.load_config(guild)
                    self.update_cache(guild.id, config)

        return self.channels[guild.id]

    # ============================================================
    # /honey set
    # ============================================================

    @honey.command(
        name="set",
        description="書き込んだ人をキックするチャンネルを設定します"
    )
    @app_commands.describe(
        channel="対象チャンネル(省略すると実行したチャンネル)"
    )
    async def honey_set(
        self,
        interaction: discord.Interaction,
        channel: discord.TextChannel | None = None
    ):

        await interaction.response.defer(ephemeral=True)

        async def reply(text: str):
            await interaction.followup.send(text, ephemeral=True)

        guild = interaction.guild

        if guild is None or not isinstance(interaction.user, discord.Member):
            await reply("❌ このコマンドはサーバー内でのみ使用できます。")
            return

        try:

            manager = self.get_permission_manager()

            if not await manager.is_admin(interaction.user):
                await reply("❌ このコマンドを使用する権限がありません。")
                return

            target = channel or interaction.channel

            if not isinstance(target, discord.TextChannel):
                await reply("❌ テキストチャンネルを指定してください。")
                return

            if target.id == (await manager.get_config_channel(guild)).id:
                await reply("❌ Botの設定チャンネルは指定できません。")
                return

            if not guild.me.guild_permissions.kick_members:
                await reply("❌ Botに「メンバーをキック」権限がありません。")
                return

            permissions = target.permissions_for(guild.me)

            if not (permissions.view_channel and permissions.send_messages):
                await reply(
                    f"❌ Botが {target.mention} を閲覧・送信できません。"
                )
                return

            async with self.lock:

                config = await manager.load_config(guild)
                honeypot = find_honeypot(config, target.id)

                # 再設定した場合は人数を引き継ぐ
                count = honeypot["count"] if honeypot else 0
                old_message_id = honeypot["message_id"] if honeypot else None

                message = await target.send(
                    WARNING_TEXT,
                    view=build_view(count)
                )

                if honeypot is None:
                    honeypot = {"channel_id": target.id}
                    config.setdefault("honeypots", []).append(honeypot)

                honeypot["message_id"] = message.id
                honeypot["count"] = count

                try:
                    await self.save_config(guild, config)
                except Exception:
                    await message.delete()
                    raise

                self.update_cache(guild.id, config)

        except Exception as e:

            print(
                f"[Honey] Failed to set up: {type(e).__name__}: {e}",
                flush=True
            )
            await reply(f"❌ 設定に失敗しました。\n`{e}`")
            return

        # 古い警告メッセージを削除
        if old_message_id is not None:

            try:
                await target.get_partial_message(old_message_id).delete()
            except discord.HTTPException:
                pass

        await reply(f"✅ {target.mention} を設定しました。")

    # ============================================================
    # /honey remove
    # ============================================================

    @honey.command(
        name="remove",
        description="キックするチャンネルの設定を解除します"
    )
    @app_commands.describe(
        channel="解除するチャンネル(省略すると実行したチャンネル)"
    )
    async def honey_remove(
        self,
        interaction: discord.Interaction,
        channel: discord.TextChannel | None = None
    ):

        await interaction.response.defer(ephemeral=True)

        async def reply(text: str):
            await interaction.followup.send(text, ephemeral=True)

        guild = interaction.guild

        if guild is None or not isinstance(interaction.user, discord.Member):
            await reply("❌ このコマンドはサーバー内でのみ使用できます。")
            return

        try:

            manager = self.get_permission_manager()

            if not await manager.is_admin(interaction.user):
                await reply("❌ このコマンドを使用する権限がありません。")
                return

            target = channel or interaction.channel

            if not isinstance(target, discord.TextChannel):
                await reply("❌ テキストチャンネルを指定してください。")
                return

            async with self.lock:

                config = await manager.load_config(guild)
                honeypot = find_honeypot(config, target.id)

                if honeypot is None:
                    await reply(f"❌ {target.mention} は設定されていません。")
                    return

                config["honeypots"].remove(honeypot)
                await self.save_config(guild, config)
                self.update_cache(guild.id, config)

        except Exception as e:

            print(
                f"[Honey] Failed to remove: {type(e).__name__}: {e}",
                flush=True
            )
            await reply(f"❌ 解除に失敗しました。\n`{e}`")
            return

        # 警告とキック人数のメッセージを削除
        try:
            await target.get_partial_message(honeypot["message_id"]).delete()
        except discord.NotFound:
            pass
        except discord.HTTPException as e:
            await reply(
                f"⚠️ {target.mention} の設定は解除しましたが、"
                f"警告メッセージを削除できませんでした。\n`{e}`"
            )
            return

        await reply(f"✅ {target.mention} の設定を解除しました。")

    # ============================================================
    # Kick
    # ============================================================

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):

        guild = message.guild
        member = message.author

        if guild is None or not isinstance(member, discord.Member):
            return

        # Bot・Webhookは対象外
        if member.bot or message.webhook_id is not None:
            return

        # 参加通知やピン留め通知などのシステムメッセージは対象外
        if message.type not in (
            discord.MessageType.default,
            discord.MessageType.reply
        ):
            return

        try:

            if message.channel.id not in await self.get_honey_channels(guild):
                return

            # 除外: 鯖主、Discordの管理者、Bot以上の位置のロール
            if (
                member.id == guild.owner_id
                or member.guild_permissions.administrator
                or member.top_role >= guild.me.top_role
            ):
                return

            # 除外: BotのAdminランク
            if await self.get_permission_manager().is_admin(member):
                return

        except Exception as e:

            # 判定できないときはキックしない
            print(
                f"[Honey] Failed to check: {type(e).__name__}: {e}",
                flush=True
            )
            return

        key = (guild.id, member.id)
        now = time.monotonic()

        if now - self.recent.get(key, float("-inf")) < 10:
            return

        self.recent[key] = now

        try:
            await member.kick(reason="Honey channel message")
        except discord.HTTPException as e:
            print(
                f"[Honey] Failed to kick {member}: "
                f"{type(e).__name__}: {e}",
                flush=True
            )
            return

        print(f"[Honey] Kicked {member} ({member.id})", flush=True)

        try:
            await self.add_count(message.channel)
        except Exception as e:
            print(
                f"[Honey] Failed to update count: "
                f"{type(e).__name__}: {e}",
                flush=True
            )

    async def add_count(self, channel: discord.TextChannel):

        async with self.lock:

            manager = self.get_permission_manager()
            config = await manager.load_config(channel.guild)
            honeypot = find_honeypot(config, channel.id)

            if honeypot is None:
                return

            honeypot["count"] += 1
            await self.save_config(channel.guild, config)

            await channel.get_partial_message(
                honeypot["message_id"]
            ).edit(view=build_view(honeypot["count"]))


async def setup(bot: commands.Bot):
    await bot.add_cog(Honey(bot))
