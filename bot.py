import logging
import os
import re
from urllib.parse import urlsplit

import discord
from discord import app_commands
from discord.ext import commands
from dotenv import load_dotenv

load_dotenv()
logging.basicConfig(level=logging.INFO)
log = logging.getLogger('tr-archives')
TOKEN = os.getenv('DISCORD_TOKEN', '')
GUILD_ID = int(os.getenv('GUILD_ID') or '0')
VERIFIED_ROLE_ID = int(os.getenv('VERIFIED_ROLE_ID') or '0')
LOCKED_ROLE_ID = int(os.getenv('LOCKED_ROLE_ID') or '0')
AUTO_LOCK = os.getenv('AUTO_LOCK', 'false').lower() == 'true'
HOOK_NAME = 'TR Archives Publisher'
NO_MENTIONS = discord.AllowedMentions.none()


def colour(value: str) -> discord.Colour:
    value = value.strip().removeprefix('#')
    if not re.fullmatch(r'[0-9a-fA-F]{6}', value):
        raise ValueError('Use a six-digit HEX colour, e.g. #2B2D31.')
    return discord.Colour(int(value, 16))


def image_url(value: str) -> str:
    if value:
        parsed = urlsplit(value)
        if parsed.scheme != 'https' or not parsed.hostname or len(value) > 2048:
            raise ValueError('Images need a direct HTTPS URL (maximum 2048 characters).')
    return value


def make_embed(title, description, hex_colour, banner='', thumbnail='', footer=''):
    description = description.replace('\\n', '\n')
    if len(title) > 256 or len(description) > 4096 or len(footer) > 2048:
        raise ValueError('Embed text is too long.')
    if len(title) + len(description) + len(footer) > 6000:
        raise ValueError('Combined embed text must not exceed 6000 characters.')
    embed = discord.Embed(title=title, description=description, colour=colour(hex_colour))
    if image_url(banner):
        embed.set_image(url=banner)
    if image_url(thumbnail):
        embed.set_thumbnail(url=thumbnail)
    if footer:
        embed.set_footer(text=footer)
    return embed


def roles_for(guild):
    verified = guild.get_role(VERIFIED_ROLE_ID)
    locked = guild.get_role(LOCKED_ROLE_ID) if LOCKED_ROLE_ID else None
    if not verified or (LOCKED_ROLE_ID and not locked):
        raise ValueError('Verification roles are missing. Ask an administrator to check configuration.')
    if locked == verified:
        raise ValueError('Verified and locked roles must be different.')
    me = guild.me
    if not me or not me.guild_permissions.manage_roles:
        raise ValueError('The bot needs Manage Roles permission.')
    for role in (verified, locked):
        if role and (role.is_default() or role.managed or role >= me.top_role):
            raise ValueError('Move the bot role above the configured verification roles.')
    # Verification must not grant moderation or administrative privileges.
    if any(getattr(verified.permissions, name, False) for name in (
        'administrator', 'manage_guild', 'manage_roles', 'manage_channels',
        'manage_webhooks', 'ban_members', 'kick_members', 'moderate_members',
        'manage_messages', 'manage_threads', 'manage_nicknames', 'mention_everyone',
        'manage_events', 'manage_expressions', 'view_audit_log', 'mute_members',
        'deafen_members', 'move_members', 'manage_guild_expressions', 'manage_emojis_and_stickers'
    )):
        raise ValueError('The verified role must be an ordinary access role, not a staff role.')
    return verified, locked


class VerifyView(discord.ui.View):
    def __init__(self, label='VERIFY'):
        super().__init__(timeout=None)
        self.verify.label = label

    @discord.ui.button(label='VERIFY', style=discord.ButtonStyle.secondary, emoji='✓', custom_id='tr_archives:verify:v1')
    async def verify(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not interaction.guild or interaction.guild.id != GUILD_ID or not isinstance(interaction.user, discord.Member):
            await interaction.response.send_message('Verification is unavailable here.', ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        member = interaction.user
        try:
            verified, locked = roles_for(interaction.guild)
            if verified in member.roles and (not locked or locked not in member.roles):
                await interaction.followup.send('You are already verified.', ephemeral=True)
                return
            if verified not in member.roles:
                await member.add_roles(verified, reason='TR Archives verification')
            if locked and locked in member.roles:
                await member.remove_roles(locked, reason='TR Archives verification')
            await interaction.followup.send('You are verified. Welcome to the TR Archives.', ephemeral=True)
        except ValueError as exc:
            await interaction.followup.send(str(exc), ephemeral=True)
        except discord.HTTPException:
            log.exception('Verification role update failed')
            await interaction.followup.send('Verification could not be completed. Try again or contact staff.', ephemeral=True)


class ArchiveBot(commands.Bot):
    async def setup_hook(self):
        self.add_view(VerifyView())
        guild = discord.Object(id=GUILD_ID)
        self.tree.copy_global_to(guild=guild)
        synced = await self.tree.sync(guild=guild)
        log.info('Synced %s commands to %s', len(synced), GUILD_ID)


intents = discord.Intents.default()
intents.members = AUTO_LOCK
bot = ArchiveBot(command_prefix=commands.when_mentioned, intents=intents, allowed_mentions=NO_MENTIONS)


async def staff_check(interaction):
    if not interaction.guild or interaction.guild.id != GUILD_ID:
        raise app_commands.CheckFailure('This command is only available in the configured TR server.')
    if not interaction.permissions.manage_guild:
        raise app_commands.CheckFailure('Manage Server permission is required.')
    return True


@bot.event
async def on_ready():
    log.info('Connected as %s', bot.user)
    await bot.change_presence(activity=discord.Game(name='Preserving the legacy'))


@bot.event
async def on_member_join(member):
    if not AUTO_LOCK or member.bot or member.guild.id != GUILD_ID:
        return
    try:
        _, locked = roles_for(member.guild)
        if locked:
            await member.add_roles(locked, reason='TR Archives: awaiting verification')
    except (ValueError, discord.HTTPException):
        log.exception('Could not assign locked role')


@bot.tree.command(name='verify-panel', description='Publish a custom verification panel')
@app_commands.guild_only()
@app_commands.default_permissions(manage_guild=True)
@app_commands.check(staff_check)
async def verify_panel(interaction: discord.Interaction, channel: discord.TextChannel,
    title: str = 'Welcome to True Rivals Archives',
    description: str = 'Preserving the history of True Rivals.\\n\\nVerify below to gain access to the archives.',
    color: str = '#2B2D31', banner: str = '', thumbnail: str = '',
    footer: str = 'TRUE RIVALS • EST. 2026', button: str = 'VERIFY'):
    await interaction.response.defer(ephemeral=True, thinking=True)
    roles_for(interaction.guild)
    if not 1 <= len(button) <= 80:
        raise ValueError('Button label must be 1–80 characters.')
    embed = make_embed(title, description, color, banner, thumbnail, footer)
    msg = await channel.send(embed=embed, view=VerifyView(button), allowed_mentions=NO_MENTIONS)
    await interaction.followup.send(f'Verification panel published: {msg.jump_url}', ephemeral=True)


async def publisher(channel, create=True):
    hooks = await channel.webhooks()
    for hook in hooks:
        if hook.type == discord.WebhookType.incoming and hook.name == HOOK_NAME and hook.user and hook.user.id == bot.user.id:
            return hook
    if not create:
        raise ValueError('No TR publisher webhook exists in this channel.')
    return await channel.create_webhook(name=HOOK_NAME, reason='TR Archives embed publisher')


@bot.tree.command(name='webhook', description='Publish a custom branded webhook embed')
@app_commands.guild_only()
@app_commands.default_permissions(manage_guild=True)
@app_commands.check(staff_check)
async def webhook(interaction: discord.Interaction, channel: discord.TextChannel, title: str, description: str,
    color: str = '#2B2D31', banner: str = '', thumbnail: str = '', footer: str = 'TRUE RIVALS • ARCHIVES',
    name: str = 'TR Archives', avatar: str = '', preview: bool = False):
    await interaction.response.defer(ephemeral=True, thinking=True)
    embed = make_embed(title, description, color, banner, thumbnail, footer)
    image_url(avatar)
    if not 1 <= len(name) <= 80:
        raise ValueError('Webhook name must be 1–80 characters.')
    if preview:
        await interaction.followup.send('Private preview (sender appearance is applied when published):', embed=embed, ephemeral=True)
        return
    hook = await publisher(channel)
    kwargs = {'username': name, 'embed': embed, 'allowed_mentions': NO_MENTIONS, 'wait': True}
    if avatar:
        kwargs['avatar_url'] = avatar
    msg = await hook.send(**kwargs)
    await interaction.followup.send(f'Published: {msg.jump_url}\nMessage ID: `{msg.id}`', ephemeral=True)


@bot.tree.command(name='webhook-edit', description='Replace an embed previously published by the TR webhook')
@app_commands.guild_only()
@app_commands.default_permissions(manage_guild=True)
@app_commands.check(staff_check)
async def webhook_edit(interaction: discord.Interaction, channel: discord.TextChannel, message_id: str,
    title: str, description: str, color: str = '#2B2D31', banner: str = '', thumbnail: str = '',
    footer: str = 'TRUE RIVALS • ARCHIVES'):
    await interaction.response.defer(ephemeral=True, thinking=True)
    if not message_id.isdecimal() or not 0 < int(message_id) < 2**64:
        raise ValueError('Provide a valid numeric Discord message ID.')
    embed = make_embed(title, description, color, banner, thumbnail, footer)
    hook = await publisher(channel, create=False)
    msg = await hook.edit_message(int(message_id), embed=embed, allowed_mentions=NO_MENTIONS)
    await interaction.followup.send(f'Updated: {msg.jump_url}', ephemeral=True)


@bot.tree.error
async def on_app_command_error(interaction, error):
    original = getattr(error, 'original', error)
    if isinstance(original, (ValueError, app_commands.CheckFailure)):
        message = str(original)
    elif isinstance(original, discord.Forbidden):
        message = 'Missing Discord permissions. Check the bot role and channel permissions.'
    elif isinstance(original, discord.NotFound):
        message = 'Message or webhook not found. Check the channel and message ID.'
    else:
        log.error('Command failed: %s', original, exc_info=(type(original), original, original.__traceback__))
        message = 'The command failed. Check the bot logs for details.'
    if interaction.response.is_done():
        await interaction.followup.send(message, ephemeral=True)
    else:
        await interaction.response.send_message(message, ephemeral=True)


if __name__ == '__main__':
    if not TOKEN or not GUILD_ID or not VERIFIED_ROLE_ID:
        raise SystemExit('Set DISCORD_TOKEN, GUILD_ID and VERIFIED_ROLE_ID before running.')
    if AUTO_LOCK and not LOCKED_ROLE_ID:
        raise SystemExit('AUTO_LOCK requires LOCKED_ROLE_ID.')
    bot.run(TOKEN, log_handler=None)
