# Dot Assistant

A small blue dot that follows your mouse. Press F9 and speak. The answer comes from the Groq cloud. Press F5 to hear it. Press F7 to read it.

## Files

- `dot_assistant.py` - the app
- `run.cmd` - starts the app
- `setup.cmd` - one-click setup (runs `setup.ps1`)
- `setup.ps1` - makes the Python environment, installs packages, makes the Desktop shortcut
- `set_key.cmd` - saves your free Groq key (runs `set_key.ps1`)
- `set_key.ps1` - asks for the key and tests it

## Steps on a new Windows PC

1. Install Python 3.12 or 3.13 from https://www.python.org/downloads/ . Tick "Add python.exe to PATH".
2. Put the 6 files in one folder, for example `C:\DotAssistant`.
3. Get a free Groq key at https://console.groq.com/keys (no card needed).
4. Double-click `setup.cmd`. It installs the packages and asks for your key.
5. Double-click the new **Dot Assistant** shortcut on your Desktop.

## Keys

- **F9** - start listening. Speak. Pause for 1.6 seconds to finish. Press F9 again to stop early.
- **F5** - read the answer aloud. Press F5 again to stop the voice.
- **F7** - show or hide the answer panel.
- **F4** - open a small box to type a question.

The tray icon near the clock has the same actions, plus **Quit** and **Start a new conversation**.

## Settings

At the top of `dot_assistant.py`:

- `DOT_SIZE = 14` - dot size in pixels
- `PANEL_ALPHA = 0.88` - panel see-through (1.0 is solid)
- `SIDEBAR_WIDTH = 380` - width of the typing box

Change a number, save, then quit the app from the tray and start it again.
