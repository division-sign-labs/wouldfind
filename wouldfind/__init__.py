"""Backtest feeds using saved results or historical web searches."""

from .agents import backtest
from .feeds import Item, apply_rule, compare_feeds

__all__ = ["Item", "apply_rule", "backtest", "compare_feeds"]
