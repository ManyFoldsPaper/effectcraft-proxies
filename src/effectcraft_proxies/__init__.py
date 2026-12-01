"""One-click preview proxies for EffectCraft projects."""

from .core import (  # noqa: F401
    PROXY_WIDTHS,
    ProxyError,
    RemovalResult,
    Result,
    fit_size,
    has_proxies,
    make_proxies,
    proxy_dir_for,
    remove_proxies,
)

__version__ = "0.2.1"
