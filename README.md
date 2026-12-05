# True Rivals Archives
A minimal single-server Discord bot: verification and branded embeds. No database required; role configuration lives in environment variables and Discord stores the published messages.

## Setup
1. Create an application and bot in https://discord.com/developers/applications. Keep its token private.
2. Install the bot to your server with the `bot` and `applications.commands` scopes. Grant Manage Roles, Manage Webhooks, View Channels, Send Messages, Embed Links, and Read Message History. No Administrator needed.
3. Put the bot role above the verified and optional locked roles. The verified role must be a normal access role, not a staff role. Set archive channel permissions so unverified members cannot view them, and everyone can view the verification channel. Configure all permissions yourself; the bot does not change channel permissions.
4. Enable Developer Mode in Discord and copy the server and role IDs. Copy `.env.example` to `.env` for local usage, or set the matching Railway variables. `LOCKED_ROLE_ID` is optional. If `AUTO_LOCK=true`, enable Server Members Intent in the developer portal; this assigns the locked role to new human members. Otherwise no privileged intent is needed. Existing members are not automatically locked.
5. Local: Python 3.11+; `pip install -r requirements.txt`, then `python bot.py`. Railway: upload the folder to a private GitHub repository, connect it to a service, and set the variables. The start command is included. Use one running instance and no HTTP healthcheck.

## Commands (Manage Server required)
- `/verify-panel`: pick a channel, optionally change title, description, colour, banner, thumbnail, footer and button label. The button is persistent after restarts. Clicking gives the verified role and removes the locked role if configured.
- `/webhook`: publish an embed with custom title, description, colour, banner, thumbnail, footer, webhook name and avatar. `preview:true` shows a private embed preview without publishing. Use direct HTTPS image links and literal `\n` for line breaks. Every message can use a different colour. The bot reuses its own incoming webhook per channel.
- `/webhook-edit`: supply a channel and message ID to replace an existing TR webhook embed. Provide the complete replacement embed. This does not change the old message's sender name/avatar and does not edit bot-authored verification panels.

Verification panels are bot-authored because the bot handles the persistent interactive component. Standard webhook announcements are actual incoming webhook messages. Click verification is an access gate, not CAPTCHA or identity verification.

## Test checklist
Publish a panel, verify using a non-staff test account, check that both role changes succeeded, restart the bot, click again, and test preview, publication and edit. Confirm unverified accounts cannot access the archive channels. This starter has not been live-tested against Discord.
