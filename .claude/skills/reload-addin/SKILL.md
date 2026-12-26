---
name: reload-addin
description: Reload a Fusion add-in in the running Fusion through the Fusion MCP, so a code change is live without Scripts and Add-Ins or a restart. Use automatically after finishing any change to files the add-in loads (Python, palette HTML/CSS/JS, resources), and when asked to reload, restart or re-run the add-in.
---

# Reload a Fusion add-in

`app.scripts` is the API behind the Scripts and Add-Ins dialog. Stopping and
running an add-in through it re-imports every module from disk.

## When to run it

Once per finished change, after `ruff` and `pytest` pass -- not after every
file edit. Skip it for changes the add-in does not load (`docs/`, `tests/`,
`tools/`, `.claude/`, `README`).

If the Fusion MCP is missing or refuses the connection, Fusion is not running:
say the change is not yet exercised in Fusion and carry on. Do not start Fusion.

## Steps

Send each script on stdin to `fusion_script.py` beside this file, run from the
repository root. It uses the Fusion MCP's `fusion_mcp_execute` over a new
connection and gives up after 25 s:

```bash
python .claude/skills/reload-addin/fusion_script.py --read-only < script.py
```

Don't use the app's own `fusion_mcp_execute` tool here. After a Fusion restart
its connection can be stale while it still reads as connected, and a call then
hangs with no time limit. `no answer` (exit 2) means Fusion is not running, is
busy or has its MCP off: say so and stop; don't keep retrying.

1. **Reload.** Set `ROOT` to the add-in's folder. Leave `--read-only` off.

   ```python
   import adsk.core

   ROOT = r"C:\Users\msft\Source\PowerTools"


   def run(_context: str):
       scripts = adsk.core.Application.get().scripts
       addin = scripts.itemByPath(ROOT)
       if addin is None:
           known = [s.folder for s in scripts if s.isAddIn and not s.isInternal]
           raise RuntimeError(f"Fusion does not know {ROOT}. Known: {known}")
       if addin.isRunning:
           addin.stop()
       print("queued:", addin.run())
   ```

2. **Verify in a second call**, with `--read-only`. `run()` only queues the
   start, so `isRunning` is still False inside the script that called it. If it
   prints `False 0`, wait a few seconds and ask again (seen to take up to 8 s).

   ```python
   import adsk.core, sys

   ROOT = r"C:\Users\msft\Source\PowerTools"


   def run(_context: str):
       addin = adsk.core.Application.get().scripts.itemByPath(ROOT)
       root = ROOT.replace("\\", "/").rstrip("/").casefold() + "/"
       files = [getattr(m, "__file__", None) or "" for m in list(sys.modules.values())]
       loaded = [f for f in files if f.replace("\\", "/").casefold().startswith(root)]
       print(addin.isRunning, len(loaded))
   ```

3. **Look for start-up errors.** `isRunning` is True even when a command failed
   to start, because `run()` in `PowerTools.py` catches and logs. Read the end
   of `cache/powertools-debug.log` (written only when `.debug` exists) from the
   reload onward for `Error` / `Traceback`. Fix what you find and reload again.

4. **Report** that the add-in was reloaded, and what still needs a person to
   click. A clean reload proves the code imports and starts, not that the
   command works.

## Rules

- **A command dialog is open**: Fusion refuses the script. Ask the user to
  finish or cancel it, then retry. Never pass `--read-only` on the reload to
  get past the check -- that is their work in progress.
- **`ROOT` must be the folder Fusion loads.** Code in a git worktree is not
  what is running; reloading then tests the old code. Say so instead.
- **Only reload the add-in you changed**, never the add-in serving the MCP.
- Reloading closes the add-in's open palettes. Reopen them to see HTML changes;
  if a palette still looks old, Fusion's browser cached it and needs a restart.
- If the add-in was stopped before you started, say that you are starting it.
- After a crash or an unclean `stop()`, controls can be duplicated or missing;
  restart Fusion rather than debugging what is left over.

Verified 2026-12-26 on `g16win.local`, production 2707.1.38: `stop()` finished
before returning and dropped all 144 modules; none were reused after `run()`.
Not yet tried on macOS. The method comes from the PowerTools-Addinmarket
installer (`commands/addinmarket/installer.py`).
