# Handing a prefix to a launcher

Use this after a run when you have chosen the executable you want to open. A result can list likely program candidates based on their names and sizes. Verify the candidate yourself. The game or application has not been tested by launching it.

## Gather the fields

- **Executable:** Use the Linux path to the selected `.exe` inside the prefix. For a candidate displayed as `C:\Games\Example\app.exe`, open the prefix's `drive_c/Games/Example/app.exe`.
- **Prefix:** Use the dedicated prefix directory shown in the run plan. This directory contains `drive_c`. Keep the prefix and its executable together.
- **Runtime:** Check which Wine or Proton version you used to prepare the prefix. A launcher can use different settings and change the prefix when it opens an application.

## Heroic

Use Heroic's manual add-game flow and select the installed executable. Review the game's Wine or Proton settings and select the dedicated prefix and compatible runner before launch. The launcher may suggest a different prefix, so verify the final path after entering the title. See the [Heroic wiki](https://github.com/Heroic-Games-Launcher/HeroicGamesLauncher/wiki) and its [Wine and Proton guide](https://github.com/Heroic-Games-Launcher/HeroicGamesLauncher/wiki/How-To%3A-Wine-and-Proton).

## Faugus

Add a local entry in Faugus. Select the executable, check the **Prefix** field, and choose a compatible Proton runner. Faugus uses UMU, so a prefix prepared in plain Wine may need a different runner or a separate test before reuse. See the [Faugus launcher project](https://github.com/Faugus/faugus-launcher).

The launcher saves its own entry. If you remove the entry later, review any option to delete the prefix before confirming. This handoff has not been tested by running a program through either launcher. A future automated handoff needs a preview of each launcher configuration write and a way to undo the entry without deleting the prefix.
