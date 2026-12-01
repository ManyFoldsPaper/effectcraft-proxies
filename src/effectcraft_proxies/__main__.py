"""Command line entry point."""

from __future__ import annotations

import argparse
import sys

from . import core

__version__ = "0.2.1"


def _human(size: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.1f} {unit}" if unit != "B" else f"{size} B"
        size /= 1024.0
    return f"{size:.1f} GB"


def _run_cli(args: argparse.Namespace) -> int:
    if args.remove:
        try:
            result = core.remove_proxies(
                args.project,
                delete_files=args.delete_files,
                detach=args.detach,
                proxy_root=args.proxy_dir,
                log=lambda line: print(line, flush=True),
            )
        except core.ProxyError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1

        what = "removed" if args.detach else "turned off"
        line = f"done: {what} {result.clips} clip(s)"
        if args.delete_files:
            line += f", deleted {result.files_deleted} file(s) ({_human(result.bytes_freed)})"
        print(line)
        return 0

    try:
        result = core.make_proxies(
            args.project,
            width=args.width,
            proxy_root=args.proxy_dir,
            log=lambda line: print(line, flush=True),
        )
    except core.ProxyError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    print(
        f"done: {result.enabled} clip(s) proxied, "
        f"{result.reused} reused, {len(result.missing_sources)} missing source(s)"
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="effectcraft-proxies",
        description="Make, enable or remove preview proxies for an EffectCraft project.",
    )
    parser.add_argument("project", nargs="?", help="path to a .ecproj file")
    parser.add_argument("--width", type=int, default=480,
                        choices=core.PROXY_WIDTHS,
                        help="proxy width in pixels (default: 480)")
    parser.add_argument("--proxy-dir", default=None,
                        help="where to keep proxies (default: the user's Videos/Movies folder)")
    parser.add_argument("--remove", action="store_true",
                        help="turn proxies off instead of creating them")
    parser.add_argument("--delete-files", action="store_true",
                        help="with --remove: also delete the proxy files")
    parser.add_argument("--detach", action="store_true",
                        help="with --remove: remove the proxy links entirely instead of switching them off")
    parser.add_argument("--cli", action="store_true",
                        help="run without the window (for scripts and tests)")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    args = parser.parse_args(argv)

    if args.delete_files and not args.remove:
        parser.error("--delete-files only makes sense together with --remove")
    if args.detach and not args.remove:
        parser.error("--detach only makes sense together with --remove")

    if args.cli or args.remove:
        if not args.project:
            parser.error("--cli needs a project path")
        return _run_cli(args)

    from .gui import run_gui

    return run_gui(args.project)


if __name__ == "__main__":
    raise SystemExit(main())
