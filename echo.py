import calendar
import logging
import math
import os
import re
import sqlite3
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import discord
from discord.ext import tasks


UNITS = {
    alias: unit
    for unit, aliases in {
        "years": "y yr years",
        "months": "mo months",
        "weeks": "w wk weeks",
        "days": "d days",
        "hours": "h hr hrs hours",
        "minutes": "m min mins minutes",
        "seconds": "s sec secs seconds",
    }.items()
    for alias in aliases.split()
}
DURATION_PART = re.compile(r"([0-9]+)([a-z]+)")
LOG = logging.getLogger("echo")


def reminder_time(duration, now):
    parts = {}
    end = 0
    for match in DURATION_PART.finditer(duration.lower()):
        amount, alias = match.groups()
        if match.start() != end or alias not in UNITS or len(amount) > 9:
            raise ValueError("Use a duration like `1d4hr` or `30min`.")
        unit = UNITS[alias]
        parts[unit] = parts.get(unit, 0) + int(amount)
        end = match.end()
    if end != len(duration) or not any(parts.values()):
        raise ValueError("Use a positive duration like `1d4hr` or `30min`.")
    months = parts.pop("years", 0) * 12 + parts.pop("months", 0)
    years, month_index = divmod(now.month - 1 + months, 12)
    year, month = now.year + years, month_index + 1
    try:
        day = min(now.day, calendar.monthrange(year, month)[1])
        due = now.replace(year=year, month=month, day=day) + timedelta(**parts)
    except (ValueError, OverflowError):
        raise ValueError("That duration is too large.") from None
    return math.ceil(due.timestamp())


def parse_command(content, bot_id):
    prefix = re.match(rf"^(?:-|<@!?{bot_id}>\s*)", content)
    if prefix is None:
        return None, ""
    words = content[prefix.end():].split(maxsplit=1)
    if not words:
        return None, ""
    command = words[0].lower()
    argument = words[1].strip() if len(words) > 1 else ""
    if command == "reminder":
        group = argument.split(maxsplit=1)
        if group and group[0].lower() in {"list", "channel", "delete"}:
            return group[0].lower(), group[1].strip() if len(group) > 1 else ""
    aliases = {
        "remindme": "create", "remind": "create", "reminder": "create",
        "reminders": "list", "creminders": "channel",
        "delreminder": "delete", "rmreminder": "delete",
        "help": "help",
    }
    return aliases.get(command), argument


class Echo(discord.Client):
    def __init__(self, db):
        intents = discord.Intents.default()
        intents.message_content = True
        super().__init__(intents=intents, allowed_mentions=discord.AllowedMentions.none())
        self.db = db

    async def on_ready(self):
        LOG.info("Echo is connected.")
        if not self.deliver_reminders.is_running():
            self.deliver_reminders.start()

    async def close(self):
        self.deliver_reminders.cancel()
        await super().close()

    async def on_message(self, message):
        if message.author.bot or message.webhook_id is not None:
            return
        command, argument = parse_command(message.content, self.user.id)
        if command == "create":
            await self.create_reminder(message, argument)
        elif command in {"list", "channel"}:
            if argument:
                await message.channel.send(f"Usage: `-reminder {command}`")
                return
            await self.list_reminders(message, channel=command == "channel")
        elif command == "delete":
            await self.delete_reminders(message, argument)
        elif command == "help":
            await message.channel.send(
                "**Echo reminder commands**\n"
                "`-remindme <time> <message>` — Schedule a reminder. Aliases: `-remind`, `-reminder`\n"
                "`-reminder list` — List your reminders and their IDs. Alias: `-reminders`\n"
                "`-reminder channel` — List reminders in this channel. Alias: `-creminders`\n"
                "`-reminder delete <id|all>` — Delete one or all of your reminders. "
                "Aliases: `-delreminder`, `-rmreminder`\n"
                "`-help` — Show this guide.\n\n"
                "**Example**\n"
                "`-remindme 1d4hr Check the bank` pings you here in 28 hours.\n"
                "Time units: `y` years, `mo` months, `w` weeks, `d` days, "
                "`h` hours, `m` minutes, `s` seconds.\n"
                "You can also mention me in place of the dash."
            )

    async def create_reminder(self, message, argument):
        parts = argument.split(maxsplit=1)
        if len(parts) != 2:
            await message.channel.send("Usage: `-remindme <time> <message>`")
            return
        duration, body = parts
        if len(body.encode("utf-16-le")) // 2 > 1800:
            await message.channel.send("Please keep your reminder under 1,801 characters.")
            return
        try:
            due = reminder_time(duration, datetime.now(timezone.utc))
        except ValueError as error:
            await message.channel.send(str(error))
            return
        with self.db:
            reminder_id = self.db.execute(
                """INSERT INTO reminders (user_id, channel_id, body, due, next_attempt)
                   VALUES (?, ?, ?, ?, ?)""",
                (message.author.id, message.channel.id, body, due, due),
            ).lastrowid
        await message.channel.send(f"Reminder **#{reminder_id}** set for <t:{due}:R>.")

    async def list_reminders(self, message, channel):
        if channel:
            rows = self.db.execute(
                "SELECT * FROM reminders WHERE channel_id = ? ORDER BY due, id",
                (message.channel.id,),
            ).fetchall()
            heading = "Active reminders in this channel"
        else:
            rows = self.db.execute(
                "SELECT * FROM reminders WHERE user_id = ? ORDER BY due, id",
                (message.author.id,),
            ).fetchall()
            heading = "Your active reminders"
        if not rows:
            await message.channel.send(f"{heading}: none.")
            return
        page = f"**{heading}**"
        for row in rows:
            line = f"\n**#{row['id']}** · <t:{row['due']}:R>"
            if channel:
                preview = " ".join(row["body"].split())
                if len(preview) > 120:
                    preview = preview[:119] + "…"
                line += f" · <@{row['user_id']}> · {discord.utils.escape_markdown(preview)}"
            if len((page + line).encode("utf-16-le")) // 2 > 2000:
                await message.channel.send(page, suppress=True)
                page = f"**{heading}**"
            page += line
        await message.channel.send(page, suppress=True)

    async def delete_reminders(self, message, argument):
        user_id = message.author.id
        if argument.lower() == "all":
            query = "DELETE FROM reminders WHERE user_id = ?"
            params = (user_id,)
        elif re.fullmatch(r"[0-9]{1,19}", argument) and 0 < int(argument) < 2**63:
            query = "DELETE FROM reminders WHERE user_id = ? AND id = ?"
            params = (user_id, int(argument))
        else:
            await message.channel.send("Usage: `-reminder delete <id|all>`")
            return
        with self.db:
            count = self.db.execute(query, params).rowcount
        if count == 0:
            await message.channel.send("No matching reminders of yours.")
        else:
            await message.channel.send(f"Deleted {count} reminder{'s' if count != 1 else ''}.")

    @tasks.loop(seconds=1)
    async def deliver_reminders(self):
        if not self.is_ready():
            return
        rows = self.db.execute(
            """SELECT id FROM reminders WHERE next_attempt <= ?
               ORDER BY next_attempt, id LIMIT 20""",
            (int(time.time()),),
        ).fetchall()
        for candidate in rows:
            row = self.db.execute(
                "SELECT * FROM reminders WHERE id = ?", (candidate["id"],)
            ).fetchone()
            if row is not None and self.is_ready():
                await self.deliver(row)

    async def deliver(self, row):
        channel = self.get_partial_messageable(row["channel_id"])
        mentions = discord.AllowedMentions(users=[discord.Object(id=row["user_id"])])
        try:
            await channel.send(
                f"<@{row['user_id']}> Reminder **#{row['id']}**\n{row['body']}",
                allowed_mentions=mentions,
                suppress=True,
            )
        except discord.NotFound:
            LOG.warning("Dropped reminder #%s because its channel is gone.", row["id"])
        except (discord.HTTPException, OSError) as error:
            LOG.warning("Delivery of reminder #%s failed (%s). Retrying.",
                        row["id"], type(error).__name__)
            with self.db:
                self.db.execute(
                    "UPDATE reminders SET next_attempt = ? WHERE id = ?",
                    (int(time.time()) + 60, row["id"]),
                )
            return
        with self.db:
            self.db.execute("DELETE FROM reminders WHERE id = ?", (row["id"],))


def open_database(path):
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.executescript("""
        CREATE TABLE IF NOT EXISTS reminders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            channel_id INTEGER NOT NULL,
            body TEXT NOT NULL,
            due INTEGER NOT NULL,
            next_attempt INTEGER NOT NULL
        );
        CREATE INDEX IF NOT EXISTS reminders_delivery ON reminders (next_attempt, id);
        CREATE INDEX IF NOT EXISTS reminders_user ON reminders (user_id, due, id);
        CREATE INDEX IF NOT EXISTS reminders_channel ON reminders (channel_id, due, id);
    """)
    return db


def main():
    directory = Path(__file__).resolve().parent
    token = os.environ.get("ECHO_DISCORD_TOKEN")
    if not token:
        token_file = directory / "echo.token"
        try:
            token = token_file.read_text(encoding="utf-8-sig").strip()
        except FileNotFoundError:
            pass
        if not token or token == "PASTE_YOUR_BOT_TOKEN_HERE":
            raise SystemExit(f"Paste your Discord bot token into {token_file}.")
    logging.basicConfig(level=logging.INFO)
    default_db = directory / "echo.sqlite3"
    db = open_database(os.environ.get("ECHO_DB_PATH", str(default_db)))
    try:
        Echo(db).run(token)
    finally:
        db.close()


if __name__ == "__main__":
    main()
