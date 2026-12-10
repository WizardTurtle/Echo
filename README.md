# Echo

Echo delivers Discord reminders in the channel where you set them and pings you when they’re due.

## Commands

| Command | Aliases | What it does |
| --- | --- | --- |
| `-remindme <time> <message>` | `-remind`, `-reminder` | Confirms the reminder ID and due time, then pings you when it is due. |
| `-reminder list` | `-reminders` | Lists the IDs and due times of your active reminders. |
| `-reminder channel` | `-creminders` | Lists active reminders in the current channel with a preview of each message. |
| `-reminder delete <id\|all>` | `-delreminder`, `-rmreminder` | Deletes one or all of your own reminders. |
| `-help` | | Shows the reminder commands and a duration example. |

You can replace the dash with an actual bot mention, as in `@Echo remindme 1d4hr Check the bank`. The duration is one word. For example, `-remindme 1d4hr Check the bank` schedules a reminder for 28 hours later.

| Unit | Accepted abbreviations |
| --- | --- |
| Years | `y`, `yr`, `years` |
| Months | `mo`, `months` |
| Weeks | `w`, `wk`, `weeks` |
| Days | `d`, `days` |
| Hours | `h`, `hr`, `hrs`, `hours` |
| Minutes | `m`, `min`, `mins`, `minutes` |
| Seconds | `s`, `sec`, `secs`, `seconds` |

Months and years use the UTC calendar and clamp to the last day of the target month when needed. Other units are elapsed time.

## Private server setup

1. Create a Discord application named **Echo** and configure its bot in the [Discord Developer Portal](https://discord.com/developers/applications).
2. In the **Bot** settings, enable **Message Content Intent** so Echo can read dash commands. [Pycord quickstart](https://docs.pycord.dev/en/master/quickstart.html)
3. Install Echo in your private server with the `bot` scope. Give it **View Channel** and **Send Messages** in the channels where you’ll test it. For threads, also grant **Send Messages in Threads**.
4. Open `echo.token` in FileZilla. Replace the placeholder with your Discord bot token on a single line, then save and upload the file. If you copied Echo to another directory, create `echo.token` beside `echo.py`. Keep this file private. An existing `ECHO_DISCORD_TOKEN` environment variable takes precedence.
5. In a Bash terminal on your test machine, run:

   ```bash
   cd /home/ubuntu/Echo  # Adjust if you copied Echo elsewhere.
   python3 -m venv .venv
   .venv/bin/python -m pip install -r requirements.txt
   .venv/bin/python echo.py
   ```

6. Send `-remindme 15s Test Echo`. Echo should confirm the reminder immediately and ping you once when it is due. Use `-reminders` to see it while it is pending.

Echo creates `echo.sqlite3` beside the script. Set `ECHO_DB_PATH` to use a different path. Run one Echo process per database. Pending reminders survive restarts, and overdue reminders are sent when Echo reconnects. A crash after Discord accepts a message but before Echo records its delivery can cause a duplicate. When a channel is gone, Echo logs and removes its undeliverable reminder.
