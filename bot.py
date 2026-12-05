import asyncio
import logging
import aiohttp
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
        persistent = discord.ui.LayoutView(timeout=None)
        persistent.add_item(discord.ui.ActionRow(PanelVerifyButton(DEFAULTS)))
        self.add_view(persistent)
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


# Components V2 panel builder. Drafts are private and never publish automatically.
DEFAULTS = {
    'title': 'The Legacy of True Rivals', 'description': 'Preserving the history, memories and legacy of True Rivals.',
    'color': '', 'banner': '', 'thumbnail': '', 'footer': 'TRUE RIVALS • ARCHIVES',
    'button': 'VERIFY', 'style': 'secondary', 'position': 'top', 'dividers': 'yes',
    'name': 'TR Archives', 'avatar': '', 'link_label': '', 'link_url': '',
}
STYLES = {'secondary': discord.ButtonStyle.secondary, 'primary': discord.ButtonStyle.primary,
          'success': discord.ButtonStyle.success, 'danger': discord.ButtonStyle.danger}


def validate_draft(d, verify):
    if not d['title'].strip() and not d['description'].strip():
        raise ValueError('Enter a title or description.')
    for field, limit in [('title', 256), ('description', 4000), ('footer', 1000),
                         ('button', 80), ('name', 80), ('link_label', 80)]:
        if len(d[field]) > limit:
            raise ValueError(f'{field.title()} is too long (max {limit}).')
    if d['color']:
        colour(d['color'])
    for field in ('banner', 'thumbnail', 'avatar', 'link_url'):
        image_url(d[field])
    if d['position'] not in ('top', 'bottom') or d['dividers'] not in ('yes', 'no'):
        raise ValueError('Banner position must be top/bottom; dividers must be yes/no.')
    if d['style'] not in STYLES or (verify and not d['button'].strip()):
        raise ValueError('Button needs a label and style: secondary, primary, success or danger.')
    if not verify and not d['name'].strip():
        raise ValueError('Webhook name is required.')
    if bool(d['link_label']) != bool(d['link_url']):
        raise ValueError('Set both link label and link URL, or leave both empty.')
    if len(d['title']) + len(d['description']) + len(d['footer']) > 3800:
        raise ValueError('Keep the combined panel text under 3800 characters.')


class PanelVerifyButton(discord.ui.Button):
    def __init__(self, d, disabled=False):
        super().__init__(label=d['button'], style=STYLES[d['style']], emoji='✓',
                         custom_id='tr_archives:verify:v2', disabled=disabled)

    async def callback(self, interaction):
        # Reuse the existing, permission-checked verification handler.
        await VerifyView().verify.callback(interaction)


def panel_view(d, verify=False, preview=False):
    validate_draft(d, verify)
    view = discord.ui.LayoutView(timeout=None)
    parts = []
    if d['banner'] and d['position'] == 'top':
        parts.append(discord.ui.MediaGallery(discord.MediaGalleryItem(d['banner'])))
    text = []
    if d['title'].strip():
        text.append(discord.ui.TextDisplay('## ' + d['title'].strip()))
    if d['description'].strip():
        text.append(discord.ui.TextDisplay(d['description'].replace('\\n', '\n')))
    if d['thumbnail']:
        parts.append(discord.ui.Section(*text, accessory=discord.ui.Thumbnail(d['thumbnail'])))
    else:
        parts.extend(text)
    if verify or d['link_url'] or d['footer']:
        if d['dividers'] == 'yes':
            parts.append(discord.ui.Separator())
    buttons = []
    if verify:
        buttons.append(PanelVerifyButton(d, disabled=preview))
    if d['link_url']:
        buttons.append(discord.ui.Button(label=d['link_label'], url=d['link_url'], disabled=preview))
    if buttons:
        parts.append(discord.ui.ActionRow(*buttons))
    if d['footer']:
        parts.append(discord.ui.TextDisplay('-# ' + d['footer']))
    if d['banner'] and d['position'] == 'bottom':
        if d['dividers'] == 'yes':
            parts.append(discord.ui.Separator())
        parts.append(discord.ui.MediaGallery(discord.MediaGalleryItem(d['banner'])))
    view.add_item(discord.ui.Container(*parts, accent_colour=colour(d['color']) if d['color'] else None))
    return view


async def publisher(channel, create=True):
    hooks = await channel.webhooks()
    for hook in hooks:
        if hook.type == discord.WebhookType.incoming and hook.name == HOOK_NAME and hook.user and hook.user.id == bot.user.id:
            return hook
    if not create:
        raise ValueError('No TR publisher webhook exists in this channel.')
    return await channel.create_webhook(name=HOOK_NAME, reason='TR Archives panel publisher')


async def update_webhook_v2(hook, message_id, view):
    # Explicit with_components avoids older discord.py webhook edit behaviour.
    if not hook.token:
        raise ValueError('Publisher webhook has no token.')
    url = f'https://discord.com/api/v10/webhooks/{hook.id}/{hook.token}/messages/{message_id}'
    payload = {'flags': 32768, 'components': view.to_components(), 'content': None,
               'embeds': [], 'attachments': [], 'allowed_mentions': {'parse': []}}
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20)) as session:
        for attempt in range(2):
            async with session.patch(url, params={'with_components': 'true'}, json=payload) as resp:
                if resp.status == 429 and attempt == 0:
                    wait = float((await resp.json()).get('retry_after', 1))
                    if wait <= 5:
                        await asyncio.sleep(wait)
                        continue
                if resp.status >= 400:
                    raise ValueError(f'Discord rejected the webhook update (HTTP {resp.status}).')
                return


TEXT_FIELDS = [('title', 'Title', 256, False), ('description', 'Description (Markdown)', 3800, True),
               ('footer', 'Footer', 1000, False)]
APPEARANCE_FIELDS = [('color', 'HEX accent (blank = none)', 7, False), ('banner', 'Banner HTTPS URL', 2048, False),
                     ('thumbnail', 'Thumbnail HTTPS URL', 2048, False), ('position', 'Banner position: top / bottom', 6, False),
                     ('dividers', 'Dividers: yes / no', 3, False)]
VERIFY_FIELDS = [('button', 'Verify button label', 80, False), ('style', 'Style: secondary / primary / success / danger', 9, False),
                 ('link_label', 'Optional link button label', 80, False), ('link_url', 'Optional link HTTPS URL', 2048, False)]
WEBHOOK_FIELDS = [('name', 'Webhook username', 80, False), ('avatar', 'Avatar HTTPS URL', 2048, False),
                  ('link_label', 'Optional link button label', 80, False), ('link_url', 'Optional link HTTPS URL', 2048, False)]


class EditDraftModal(discord.ui.Modal):
    def __init__(self, editor, fields, title):
        super().__init__(title=title, timeout=300)
        self.editor = editor
        self.inputs = {}
        for key, label, limit, paragraph in fields:
            item = discord.ui.TextInput(label=label, default=editor.data[key], required=False,
                max_length=limit, style=discord.TextStyle.paragraph if paragraph else discord.TextStyle.short)
            self.inputs[key] = item
            self.add_item(item)

    async def on_submit(self, interaction):
        e = self.editor
        if not await e.authorized(interaction):
            return
        if e.state['closed'] or e.state['busy']:
            await interaction.response.send_message('This draft is closed or publishing.', ephemeral=True)
            return
        candidate = dict(e.data)
        candidate.update({key: str(item.value) for key, item in self.inputs.items()})
        for key in ('color', 'position', 'dividers', 'style'):
            candidate[key] = candidate[key].strip().lower()
        for key in ('banner', 'thumbnail', 'avatar', 'link_url', 'link_label'):
            candidate[key] = candidate[key].strip()
        try:
            validate_draft(candidate, e.verify)
            # Build first so invalid input cannot replace a working draft.
            refreshed = DraftEditor(e.owner, e.channel, candidate, e.verify, e.message_id, e.state)
            await interaction.response.edit_message(view=refreshed, allowed_mentions=NO_MENTIONS)
        except (ValueError, discord.HTTPException) as exc:
            message = str(exc) if isinstance(exc, ValueError) else 'Discord rejected that layout. Your old draft is unchanged.'
            await interaction.response.send_message(message, ephemeral=True)
            return
        e.stop()


class DraftEditor(discord.ui.LayoutView):
    def __init__(self, owner, channel, data, verify=False, message_id=None, state=None):
        super().__init__(timeout=600)
        self.owner, self.channel, self.data, self.verify, self.message_id = owner, channel, data, verify, message_id
        self.state = state if state is not None else {'closed': False, 'busy': False}
        # Reparent a newly built public container into the private preview.
        public = panel_view(data, verify, preview=True)
        container = public.children[0]
        public.remove_item(container)
        self.add_item(container)
        sender = 'Bot account' if verify else f"Webhook: {data['name']}"
        self.add_item(discord.ui.TextDisplay(f'-# PRIVATE PREVIEW • {channel.mention} • {sender}\n-# Nothing is sent until you press Publish. Webhook avatar/name are applied on publication.'))
        controls = discord.ui.ActionRow()
        for label, style, callback in [
            ('Publish' if not message_id else 'Save changes', discord.ButtonStyle.success, self.publish),
            ('Edit text', discord.ButtonStyle.secondary, self.edit_text),
            ('Appearance', discord.ButtonStyle.secondary, self.edit_appearance),
            ('Buttons' if verify else 'Sender / link', discord.ButtonStyle.secondary, self.edit_extra),
            ('Cancel', discord.ButtonStyle.danger, self.cancel),
        ]:
            button = discord.ui.Button(label=label, style=style)
            button.callback = callback
            controls.add_item(button)
        self.add_item(controls)

    async def authorized(self, interaction):
        if interaction.user.id != self.owner or not interaction.guild or interaction.guild.id != GUILD_ID or not interaction.permissions.manage_guild:
            await interaction.response.send_message('This editor is restricted to its creator with Manage Server.', ephemeral=True)
            return False
        return True

    async def interaction_check(self, interaction):
        if not await self.authorized(interaction):
            return False
        if self.state['closed'] or self.state['busy']:
            await interaction.response.send_message('This draft is closed or publishing.', ephemeral=True)
            return False
        return True

    async def edit_text(self, interaction):
        await interaction.response.send_modal(EditDraftModal(self, TEXT_FIELDS, 'Edit panel text'))

    async def edit_appearance(self, interaction):
        await interaction.response.send_modal(EditDraftModal(self, APPEARANCE_FIELDS, 'Edit appearance'))

    async def edit_extra(self, interaction):
        fields = VERIFY_FIELDS if self.verify else WEBHOOK_FIELDS
        if self.message_id and not self.verify:
            fields = WEBHOOK_FIELDS[2:]  # Discord cannot change sender on an existing webhook message.
        await interaction.response.send_modal(EditDraftModal(self, fields, 'Edit buttons and sender'))

    async def cancel(self, interaction):
        self.state['closed'] = True
        await interaction.response.edit_message(view=notice('Draft cancelled. Nothing was published.'))
        self.stop()

    async def publish(self, interaction):
        self.state['busy'] = True
        await interaction.response.defer(thinking=False)
        try:
            view = panel_view(self.data, self.verify)
            if self.verify:
                roles_for(interaction.guild)
                msg = await self.channel.send(view=view, allowed_mentions=NO_MENTIONS)
                url = msg.jump_url
            else:
                hook = await publisher(self.channel, create=not bool(self.message_id))
                if self.message_id:
                    await update_webhook_v2(hook, self.message_id, view)
                    url = f'https://discord.com/channels/{GUILD_ID}/{self.channel.id}/{self.message_id}'
                else:
                    kwargs = {'username': self.data['name'], 'view': view, 'wait': True, 'allowed_mentions': NO_MENTIONS}
                    if self.data['avatar']:
                        kwargs['avatar_url'] = self.data['avatar']
                    msg = await hook.send(**kwargs)
                    url = msg.jump_url
        except Exception as exc:
            self.state['busy'] = False
            # Never log webhook URLs/tokens from HTTP client exceptions.
            message = str(exc) if isinstance(exc, ValueError) else 'Publication failed. Check bot permissions and image URLs, then retry.'
            log.warning('Panel publication failed: %s', type(exc).__name__)
            await interaction.followup.send(message, ephemeral=True)
            return
        self.state['closed'] = True
        self.state['busy'] = False
        self.stop()
        await interaction.edit_original_response(view=notice(f'Panel {"updated" if self.message_id else "published"}: [Open message]({url})'))


def notice(text):
    view = discord.ui.LayoutView(timeout=None)
    view.add_item(discord.ui.TextDisplay(text))
    return view


@bot.tree.command(name='verify-panel', description='Open a private verification panel builder')
@app_commands.guild_only()
@app_commands.default_permissions(manage_guild=True)
@app_commands.check(staff_check)
async def verify_panel(interaction: discord.Interaction, channel: discord.TextChannel):
    roles_for(interaction.guild)
    d = dict(DEFAULTS, title='Welcome to True Rivals Archives',
             description='Preserving the history, achievements and memories of True Rivals.\n\n**Verify below to access the archives.**',
             footer='TRUE RIVALS • EST. 2026')
    await interaction.response.send_message(view=DraftEditor(interaction.user.id, channel, d, True),
                                            ephemeral=True, allowed_mentions=NO_MENTIONS)


@bot.tree.command(name='webhook', description='Open a private Components V2 webhook builder')
@app_commands.guild_only()
@app_commands.default_permissions(manage_guild=True)
@app_commands.check(staff_check)
async def webhook(interaction: discord.Interaction, channel: discord.TextChannel):
    await interaction.response.send_message(view=DraftEditor(interaction.user.id, channel, dict(DEFAULTS)),
                                            ephemeral=True, allowed_mentions=NO_MENTIONS)


def read_existing_panel(msg):
    d = dict(DEFAULTS, title='', description='', footer='', name=msg.author.name)
    if msg.embeds:
        e = msg.embeds[0]
        d.update(title=e.title or '', description=e.description or '', footer=e.footer.text or '',
                 banner=e.image.url or '', thumbnail=e.thumbnail.url or '',
                 color=f'#{e.colour.value:06x}' if e.colour else '')
        return d
    texts = []
    def walk(items):
        for item in items:
            if isinstance(item, discord.ui.Container):
                if item.accent_colour is not None:
                    d['color'] = f'#{item.accent_colour.value:06x}'
                walk(item.children)
            elif isinstance(item, discord.ui.Section):
                if isinstance(item.accessory, discord.ui.Thumbnail):
                    d['thumbnail'] = item.accessory.media.url
                walk(item.children)
            elif isinstance(item, discord.ui.TextDisplay):
                if item.content.startswith('## ') and not d['title']:
                    d['title'] = item.content[3:]
                elif item.content.startswith('-# '):
                    d['footer'] = item.content[3:]
                else:
                    texts.append(item.content)
            elif isinstance(item, discord.ui.MediaGallery) and item.items:
                d['banner'] = item.items[0].media.url
                d['position'] = 'bottom' if d['title'] or texts else 'top'
            elif isinstance(item, discord.ui.ActionRow):
                walk(item.children)
            elif isinstance(item, discord.ui.Button) and item.url:
                d['link_label'], d['link_url'] = item.label or 'Open', item.url
            elif isinstance(item, discord.ui.Separator):
                d['dividers'] = 'yes'
    d['dividers'] = 'no'
    walk(discord.ui.LayoutView.from_message(msg).children)
    d['description'] = '\n'.join(texts)
    return d


@bot.tree.command(name='webhook-edit', description='Preview and edit an existing TR webhook panel')
@app_commands.guild_only()
@app_commands.default_permissions(manage_guild=True)
@app_commands.check(staff_check)
async def webhook_edit(interaction: discord.Interaction, channel: discord.TextChannel, message_id: str):
    if not message_id.isdecimal() or not 0 < int(message_id) < 2**64:
        raise ValueError('Provide a valid numeric Discord message ID.')
    await interaction.response.defer(ephemeral=True, thinking=True)
    hook = await publisher(channel, create=False)
    msg = await hook.fetch_message(int(message_id))
    d = read_existing_panel(msg)
    await interaction.edit_original_response(view=DraftEditor(interaction.user.id, channel, d, False, int(message_id)),
                                             allowed_mentions=NO_MENTIONS)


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
