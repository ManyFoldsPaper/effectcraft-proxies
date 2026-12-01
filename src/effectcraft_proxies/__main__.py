"""Command line entry point."""

from __future__ import annotations

import argparse
import sys

from . import core

__version__ = "0.1.0"


def _run_cli(args: argparse.Namespace) -> int:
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
        description="Make and enable preview proxies for an EffectCraft project.",
    )
    parser.add_argument("project", nargs="?", help="path to a .ecproj file")
    parser.add_argument("--width", type=int, default=480,
                        choices=core.PROXY_WIDTHS,
                        help="proxy width in pixels (default: 480)")
    parser.add_argument("--proxy-dir", default=None,
                        help="where to keep proxies (default: the user's Videos/Movies folder)")
    parser.add_argument("--cli", action="store_true",
                        help="run without the window (for scripts and tests)")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    args = parser.parse_args(argv)

    if args.cli:
        if not args.project:
            parser.error("--cli needs a project path")
        return _run_cli(args)

    from .gui import run_gui

    return run_gui(args.project)


if __name__ == "__main__":
    raise SystemExit(main())
