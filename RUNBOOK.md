# Runbook — Windows Explorer file copy/paste failure

## Use when

- On the Desktop or in File Explorer, **Copy** appears to work but **Paste** is grey.
- Drag-and-drop still works.
- Text copy/paste in a newly opened app may still work.

## Safety

- Finish active file transfers and save work first.
- Restarting Explorer closes folder windows and briefly redraws the desktop; it does not delete files.
- Change one thing at a time. Registry edits and stopping security or clipboard tools are not first-line fixes.

## Diagnose

1. **Reproduce the exact symptom.**
   - Copy one file, wait 10 seconds, then paste it into another folder.
   - Pass: Paste is enabled and the file appears.
   - Fail: Paste stays grey or nothing appears.

2. **Check whether the failure is file-only.**
   - Open a new Notepad window, type `CLIPBOARD_TEST`, select it, and test Ctrl+C / Ctrl+V.
   - If text works but files fail, focus on Explorer's shell clipboard state.

3. **Look for delayed data loss.**
   - If Copy succeeds but Paste is grey only after a delay, the clipboard data is likely being cleared or losing its owner.
   - Record the time, active apps, and whether the source window stayed open.

Completion: the failing scope and the delayed-paste result are recorded.

## Fix

1. **Restart Explorer.**
   - Task Manager: **Details** → **Windows Explorer** → **Restart**.
   - PowerShell alternative:

     ```powershell
     Stop-Process -Name explorer -Force
     Start-Process explorer
     ```

   Completion: a new `explorer.exe` process is running and **Responding** is true.

2. **Rerun the original test twice.**
   - Copy the same file, wait 10 seconds, then paste.
   - Pass only if both runs keep Paste enabled and create the destination file.

3. **If it still fails, reset wider state.**
   - Sign out and back in, or restart Windows.
   - Check that the Clipboard User Service is running:

     ```powershell
     Get-CimInstance Win32_Service | Where-Object Name -like 'cbdhsvc_*'
     ```

   - If the session is Remote Desktop, confirm `rdpclip.exe` is running.
   - Review recently installed clipboard managers, shell extensions, and context-menu tools. Disable one at a time and rerun the delayed test.

## Workaround

- Files: use drag-and-drop while the clipboard path is broken.
- Text: try a newly opened app; use that app's Edit menu if its shortcuts are disabled.

## Observed incident — 2026-11-30

- Windows 10; Desktop file Copy produced 4 clipboard formats.
- About 6 seconds later, the clipboard sequence changed and the format count dropped to 0.
- Paste was grey because the copied file data had disappeared.
- Restarting Explorer restored normal file copy/paste.
- The direct cause was an invalid Explorer clipboard state. The original trigger was not identified.

## Done criteria

- The original file **Copy → wait 10 seconds → Paste** test passes twice.
- Explorer is running and responding.
- Any recurrence is recorded with its timing and active third-party tools.
