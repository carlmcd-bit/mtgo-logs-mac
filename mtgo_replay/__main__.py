"""Command line entry point:  py -m mtgo_replay [--last N] [--watch] [--serve] [--launch]"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from . import clientlog, paths
from .gamelog import read_match
from .launcher import data_home, frozen, launch, output_home, saved_output
from .pipeline import Context, process_match

ROOT = Path(__file__).resolve().parent.parent
# the installed app keeps its files in %LOCALAPPDATA%\MTGO Replay (macOS: ~/Library/Application Support
# and ~/Documents); a source checkout next to the code.  MTGO_REPLAY_OUT / MTGO_REPLAY_DATA override both.
# The reviews folder chosen in the Mac app (Set Output Directory…) is remembered in <data>/settings.json
# and used whenever --out / MTGO_REPLAY_OUT don't say otherwise.
DEFAULT_OUT = Path(os.environ.get("MTGO_REPLAY_OUT") or (output_home() if frozen() else ROOT / "output")).expanduser()
DEFAULT_DATA = Path(os.environ.get("MTGO_REPLAY_DATA") or (data_home() if frozen() else ROOT) / "data").expanduser()


def main(argv=None):
    ap = argparse.ArgumentParser(description="Per-action game reviews from MTGO game logs")
    ap.add_argument("--last", type=int, default=10, help="number of most recent matches to process (default 10)")
    ap.add_argument("--out", type=Path,
                    help=f"output folder (default: the one chosen in the Mac app, else {DEFAULT_OUT}; "
                         "env MTGO_REPLAY_OUT)")
    ap.add_argument("--data", type=Path, default=DEFAULT_DATA,
                    help=f"cache and archive folder (default {DEFAULT_DATA}; env MTGO_REPLAY_DATA)")
    ap.add_argument("--me", help="your MTGO account name, if it is detected wrongly (env MTGO_PLAYER)")
    ap.add_argument("--apps-root", type=Path,
                    help="MTGO's Apps/2.0 folder, if it isn't found automatically (env MTGO_APPS_ROOT)")
    ap.add_argument("--wine-prefix", type=Path, action="append",
                    help="macOS/Linux: Wine prefix MTGO runs in, or a folder of prefixes; repeatable "
                         "(env MTGO_WINE_PREFIX; default: MTGO-Mac, CrossOver and ~/.wine* are searched)")
    ap.add_argument("--match", help="process only the match whose id starts with this")
    ap.add_argument("--archive-only", action="store_true",
                    help="only save MTGO's client-log snapshots, generate nothing")
    ap.add_argument("--watch", action="store_true",
                    help="keep running and generate reviews automatically when a match ends")
    ap.add_argument("--interval", type=float, default=30, help="seconds between checks in --watch mode")
    ap.add_argument("--idle", type=float, default=10,
                    help="minutes without changes after which an unfinished match is processed anyway")
    ap.add_argument("--serve", action="store_true", help="open the web viewer for the generated reviews")
    ap.add_argument("--port", type=int, default=8765, help="port for --serve (default 8765)")
    ap.add_argument("--no-browser", action="store_true", help="with --serve: don't open the browser")
    ap.add_argument("--background", action="store_true",
                    help="watcher + web viewer in one process, no window (what the installed app runs)")
    ap.add_argument("--launch", action="store_true",
                    help="start the background process if needed and open the viewer (the app's double-click)")
    ap.add_argument("--menubar", action="store_true",
                    help="macOS: run as a menu bar app (watcher + viewer; needs `pip install rumps`)")
    argv = sys.argv[1:] if argv is None else argv
    if frozen() and not [a for a in argv if not a.startswith("-psn_")]:
        # double-clicking the app: MTGO Replay.exe opens the viewer, the Mac app lives in the menu bar
        argv = ["--menubar"] if sys.platform == "darwin" else ["--launch"]
    args = ap.parse_args(argv)
    args.data = args.data.expanduser()
    if args.out is None:
        args.out = DEFAULT_OUT if os.environ.get("MTGO_REPLAY_OUT") else (saved_output(args.data) or DEFAULT_OUT)
    args.out = args.out.expanduser()
    if args.me:
        os.environ["MTGO_PLAYER"] = args.me          # read by pipeline.detect_me, also in the watcher
    if args.apps_root or args.wine_prefix:
        paths.configure(args.apps_root, args.wine_prefix)
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass

    if args.serve:
        from .server import serve
        serve(args.out, args.data, args.port, not args.no_browser)
        return

    if args.menubar:
        from .macapp import main as menubar
        menubar(args.out, args.data, args.interval)
        return

    if args.launch:
        launch(args.data, args.out)
        return

    if args.watch or args.background:
        from .watch import run
        run(args.out, args.data, args.interval, args.idle, with_server=args.background,
            first_batch=10 if args.background else 0)
        return

    archived = clientlog.archive(args.data / "clientlogs")
    if archived:
        print(f"Archived MTGO client log snapshots: {', '.join(p.name for p in archived)}")
    if args.archive_only:
        return

    files = paths.game_log_files()
    if not files:
        sys.exit("No Match_GameLog_*.dat files found. Looked in: " + paths.describe_roots())
    ctx = Context.load(args.out, args.data, files=files)
    print(f"Player detected: {ctx.me}  ·  {len(files)} match logs found  ·  {len(ctx.decks)} saved decks")

    matches = []
    for f in files:
        try:
            m = read_match(f)
        except Exception as e:
            print(f"  skipped {f.name}: {e}")
            continue
        if not m.games or (args.match and not m.match_id.startswith(args.match)):
            continue
        matches.append(m)
        if len(matches) >= args.last:
            break

    for m in reversed(matches):
        out_dir = process_match(ctx, m)
        print(f"  {out_dir.name}: {len(m.games)} game(s)")
    print(f"Done. Output in {args.out}")


if __name__ == "__main__":
    main()
