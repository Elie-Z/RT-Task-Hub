# RTEM Task Hub

A Windows desktop application that helps an RT Engagement Manager run the day:
tasks, team time off, time corrections, coaching, client escalations, important links
and a week calendar in one place. It is made for one person on one computer, needs no account, and keeps
all data on that computer.

![Dashboard with the week calendar](docs/screenshots/dashboard.png)

## Download

Get it from the **[latest release](https://github.com/Elie-Z/RT-Task-Hub/releases/latest)**.
Python is not needed.

| File | Who it is for |
|---|---|
| `RTEM-Task-Hub-Setup-<version>.exe` | **Most people.** Installs the application with a Start menu shortcut. |
| `RT-Task-Hub-<version>-portable.zip` | Nobody directly: installed copies update themselves from it. |
| `SHA256SUMS.txt` | Checksums, to verify a download. |

It requires 64-bit Windows 10 or 11.

Version 1.0 was called RT Task Hub. The ZIP file and the data folder keep that name, so
that existing installations keep updating and keep their data.

### Install

1. Run the Setup file. Administrator rights are not needed.
2. The application is not digitally signed, so Windows may show "Windows protected
   your PC". If you downloaded the file from the link above, choose **More info**,
   then **Run anyway**.
3. Start **RTEM Task Hub** from the Start menu.

To verify a download, compare the result of this PowerShell command with
`SHA256SUMS.txt`:

```powershell
Get-FileHash .\RTEM-Task-Hub-Setup-1.6.0.exe -Algorithm SHA256
```

## What it does

- **Dashboard:** one mark for every task, grouped as overdue, in progress, to do and
  completed, with overall and per-category progress and the open tasks that come next.
- **Week calendar:** events, task due dates, approved PTO, coaching sessions, and the
  escalations and coaching actions that are due. A line in today's column shows the time.
- **Reminders:** a bar in the window and a Windows notification. The application
  must be running (minimized is fine). A reminder missed while it was closed is
  shown at the next start if the event is not over.
- **Calendar sync:** shows Google, Outlook, iCloud and other calendars through their
  private iCal link, every 15 minutes or with the Refresh button. It is one-way: changes
  made here are not sent back.
- **Coaching from a calendar:** a connected calendar can create coaching cards, either from
  every event or from those whose title starts with "Coaching". The cards follow later
  changes. If you changed a card too, or an event disappears, the application asks. It is
  off until you choose it under Settings.
- **Add to Outlook:** opens Outlook on the web with a coaching session or calendar event
  filled in, for you to save. When it comes back through the calendar link, it is shown once.
- **Meetings:** five slots for each day, filled with the meetings in the week calendar and
  in connected calendars, with notes and a tick when done. Further meetings are shown too.
  Notes stay when a meeting is moved or disappears from its calendar.
- **Board:** To Do, In Progress and Completed columns with drag and drop, search,
  and filters by category and priority. It starts with a list of typical tasks.
- **Repeating tasks and history:** a completed task can return every day, weekday,
  week or month. Each completion is recorded, and whether it was late.
- **Team:** the RT list, PTO requests (review, approve, mark as plotted) and time
  corrections (validate or reject). Here and on the next three pages, the row under the
  mouse shows what can be done with it.
- **Coaching:** check-ins and coaching sessions with each RT, with discussion notes
  before, a log after, and an action plan with due dates.
- **Escalations:** client, issue, next step, due date, priority and status.
- **Engagement:** activities for the RTs, with instructions and a link to copy into a chat,
  a follow-up date, who has answered or took part, and how often each RT joins. Nothing is
  sent by the application.
- **One entry for both:** every task in the Coaching or Escalations category is also on
  that page, and everything added there is a card on the board. Both show the same record,
  so a change in one place is a change in the other.
- **Important Links:** a library of web addresses of work documents in four categories,
  with search. It stores only the address and opens it in the default browser; it never
  visits or downloads the document.
- **Settings:** add and rename categories, connect calendars, and see where the data is
  stored, with buttons to open the folder and copy the path.
- **Motion:** short animations show what has changed. They follow the Windows setting
  "Show animations in Windows".

| Board | Team | Coaching |
|---|---|---|
| ![Board](docs/screenshots/board.png) | ![Team page](docs/screenshots/team.png) | ![Coaching page](docs/screenshots/coaching.png) |

| Meetings | Escalations | Important Links |
|---|---|---|
| ![Meetings page](docs/screenshots/meetings.png) | ![Escalations page](docs/screenshots/escalations.png) | ![Important Links page](docs/screenshots/links.png) |

| Engagement | Settings |
|---|---|
| ![Engagement page](docs/screenshots/engagement.png) | ![Settings page](docs/screenshots/settings.png) |

The names in these pictures are invented.

## Status and roadmap

Version 1.0 was the first stable release, 1.1 brought the current design, 1.2 added
coaching, important links and a livelier interface, 1.3 joined coaching and
escalations with the board and with Outlook, 1.4 added meetings, 1.5 refined the design,
and 1.6 added engagement activities and settings. Everything listed above is available.

**Planned, not available yet:**

- HubSpot ticket management
- CSV export

## Updates

`RTEM Task Hub.exe` is a small launcher. Each time it is opened, it:

1. Stops if the application is already open.
2. Asks GitHub for the latest release of this repository. Drafts and pre-releases
   are ignored.
3. Compares version numbers. If the installed version is current, it starts it.
4. Otherwise downloads the new version, compares it with its SHA-256 checksum, and
   unpacks it in a separate folder.
5. Test-starts the new version with a *copy* of the database. Only if that works
   does the new version take the place of the old one.

![The launcher downloading an update](docs/screenshots/launcher.png)

If there is no internet connection, the installed version starts. If an update
fails or is interrupted at any point, the installed version is kept and started,
and the launcher tries again next time. Updates never change the user's data.

The launcher does not update itself. If a release needs a newer launcher, its notes
say so; run the new Setup file over the existing installation. The same goes for the name
and icon of a version 1.0 shortcut: only the new Setup file changes those.

## Your data

Everything is stored in `%LOCALAPPDATA%\RT Task Hub`, outside the program folder:

| File | Contents |
|---|---|
| `taskhub.db` | All tasks, records and settings (SQLite) |
| `taskhub-backup-v….db` | Copies made automatically before a new version changes the database structure |
| `launcher.log` | Update history, useful if something goes wrong |

Installing, updating and uninstalling never delete or overwrite this folder. To
remove your data as well, delete the folder yourself after uninstalling.

**Company logo:** to show one in the sidebar, save it in this folder as `logo.png` and
restart the application. The sidebar is dark blue, so use a version made for dark
backgrounds. Only use a logo you have permission to use.

**Back up:** close the application and copy `taskhub.db` to a safe place. The
automatic copies are on the same disk, so they do not protect against losing the
computer.

**Restore:** close the application, rename the current `taskhub.db` to keep it, then
copy the backup into the folder as `taskhub.db`.

**Privacy:** the database is not encrypted, and it can contain staff records, coaching
notes, private calendar links and the addresses of internal documents. Protect the
Windows account and any backups. The application uses the internet only to check for
updates on GitHub and to read the calendars you connect; it sends no data about you or
your tasks. The exception is **Add to Outlook**, which passes the title and time of the
session or event you chose to Outlook on the web, never its notes.

## Development

Built with Python 3.14, PySide6 (Qt Widgets), SQLite, icalendar and
recurring-ical-events. Packaged with PyInstaller and Inno Setup.

```powershell
py -m venv .venv
.venv\Scripts\python -m pip install -r requirements-dev.txt
.venv\Scripts\python main.py
.venv\Scripts\python -m pytest
```

`requirements.txt` holds only what the application needs to run. Tests use temporary
databases. To run the application without touching your real data, set a different
folder first:

```powershell
$env:TASKHUB_DATA_DIR = "C:\Temp\taskhub-dev"
```

### Structure

| Path | Responsibility |
|---|---|
| `main.py` | Starts the application |
| `launcher.py` | Launcher window: updates, then starts the application |
| `taskhub/updater.py` | Finding, verifying and installing releases |
| `taskhub/single_instance.py` | Prevents running twice |
| `taskhub/app.py` | Startup and the self-check used by updates |
| `taskhub/config.py` | Data folder location |
| `taskhub/core/` | Data types and rules; no database or interface code |
| `taskhub/database/` | All SQL: connection, migrations, one repository per kind of record |
| `taskhub/sync/` | Downloads and reads outside calendars |
| `taskhub/ui/` | Qt windows and widgets; no SQL |
| `taskhub/ui/theme.py` | The visual design: colours, typography and stylesheet |
| `taskhub/ui/assets/` | The icon set, as SVG files |
| `release/` | Build script, installer definition, icon |
| `check_database.py` | Prints the contents of the database |

`core` knows nothing of the other layers, `database` uses `core`, and `ui` uses both.
Pages report changes with signals, and the main window refreshes what is shown.

### Changing the database structure

Append a function to `MIGRATIONS` in `taskhub/database/migrations.py`. Never edit a
released migration, because existing databases have already run it. The starter tasks
are loaded by a migration too, so they are added only once.

### Making a release

Requires [Inno Setup 6](https://jrsoftware.org/isinfo.php).

1. Change `__version__` in `taskhub/__init__.py`, run the tests, commit and push.
2. Build. The script refuses to run with uncommitted changes:

   ```powershell
   powershell -ExecutionPolicy Bypass -File release\build.ps1
   ```

3. Try the files in `dist\release`.
4. Publish all three files, including the ZIP that updates need, on GitHub under the tag `v<version>`. Users receive the update
   the next time they open the application, so publish only what has been tested:

   ```powershell
   gh release create v1.6.0 (Get-ChildItem dist\release).FullName --title "RTEM Task Hub 1.6.0" --notes "What is new"
   ```

Keep the `--self-check` option, the file names and the ZIP layout as they are:
launchers that are already installed depend on them.

## Third-party software

The Windows download includes Python, Qt and PySide6 (used under the LGPL v3),
icalendar, recurring-ical-events and their dependencies, each under its own license.
