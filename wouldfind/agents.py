"""Replay one or two trusted Python feed builders against a dated search function."""

from copy import deepcopy
from pathlib import Path
from threading import Lock

from .feeds import compare_feeds
from .snapshot import (
    AUTO_COST,
    Observations,
    Store,
    as_item,
    check_window,
    dates,
    index_path,
    request,
)
from .summary import enrich


def _name(strategy):
    return (
        strategy
        if isinstance(strategy, str)
        else getattr(strategy, "__name__", type(strategy).__name__)
    )


class _Day:
    """One date and one strategy. A saved callback cannot search outside its turn."""

    def __init__(self, day, store, feed, max_queries):
        self.day = day
        self.store = store
        self.feed = feed
        self.max_queries = max_queries
        self.pages = {}
        self.queries = []
        self.active = True
        self.failure = None
        self.lock = Lock()

    def search(self, query):
        # A threaded callback cannot race the per-day limit or the shared budget.
        with self.lock:
            self._check_searches()
            try:
                return self._search(query)
            except Exception as exc:
                self.failure = exc
                raise

    def _check_searches(self):
        # A framework may catch a tool error and try again or return an empty feed.
        if self.failure is not None:
            raise ValueError(
                f"An agent search failed on {self.day}: {self.failure}"
            ) from self.failure

    def _search(self, query):
        if not self.active:
            raise ValueError("This day's search is closed")
        if len(self.queries) >= self.max_queries:
            raise ValueError(f"Daily search limit reached for {self.day}")
        payload = request(query, self.day.isoformat())
        path = index_path(self.store.root, payload)
        cached = self.store.cached
        self.queries.append(payload["query"])
        pages = self.store.fetch(payload, path)
        self.feed.record(pages, self.store.cached > cached)
        for page in pages:
            self.pages.setdefault(page["url"], page)
        return deepcopy(pages)

    def run(self, strategy):
        try:
            selected = (
                self.search(strategy)
                if isinstance(strategy, str)
                else strategy(self.day, self.search)
            )
            if isinstance(selected, (str, dict)):
                raise TypeError("Return an iterable of pages or URLs, such as [url]")
            chosen = {}
            for entry in selected:
                url = entry["url"] if isinstance(entry, dict) else entry
                if not isinstance(url, str) or url not in self.pages:
                    raise ValueError(
                        f"Selected a URL outside this feed's search results for {self.day}"
                    )
                chosen[url] = self.pages[url]
            for page in chosen.values():
                self.feed.keep(as_item(page, self.day))
        finally:
            with self.lock:
                self.active = False
        self._check_searches()
        return {
            "date": self.day.isoformat(),
            "queries": self.queries,
            "retrieved": list(self.pages),
            "selected": list(chosen),
        }


def backtest(
    first,
    second=None,
    *,
    days=7,
    end=None,
    out="runs/snapshots",
    labels=None,
    names=None,
    max_queries_per_day=4,
    go=False,
    max_usd=None,
    on_progress=None,
):
    """Run a query string or a function(day, search) returning chosen pages or URLs.

    The search function is cache-only unless go=True and max_usd is set. The cap is
    shared by all Exa calls. Callbacks are your own code and must handle any other
    costs, external tools, time boundaries and state themselves.
    """
    strategies = {"feed": first} if second is None else {"before": first, "after": second}
    if type(go) is not bool:
        raise TypeError("Use go=True to authorize new Exa requests")
    if on_progress is not None and not callable(on_progress):
        raise TypeError("on_progress must be a callback")
    if type(max_queries_per_day) is not int or max_queries_per_day < 1:
        raise ValueError("Use a positive max_queries_per_day")
    for strategy in strategies.values():
        if not callable(strategy) and not (isinstance(strategy, str) and strategy.strip()):
            raise TypeError("Use a search query or a function(day, search)")
    if names is None:
        names = [_name(strategy) for strategy in strategies.values()]
    if (
        not isinstance(names, (list, tuple))
        or len(names) != len(strategies)
        or any(not isinstance(v, str) or not v.strip() for v in names)
    ):
        raise ValueError("Provide one name for each feed")
    window = dates(days, end)
    check_window(labels, window[0], window[-1])
    store = Store(Path(out), go=go, max_usd=max_usd)
    feeds = {side: Observations() for side in strategies}
    history = {side: [] for side in strategies}
    for day in window:
        for side, strategy in strategies.items():
            turn = _Day(day, store, feeds[side], max_queries_per_day)
            result = turn.run(strategy)
            history[side].append(result)
            if on_progress is not None:
                on_progress(side, day, len(result["queries"]), len(result["selected"]))
    items = [list(feed.items.values()) for feed in feeds.values()]
    report = compare_feeds(*items, labels=labels)
    report.update(
        names=dict(zip(strategies, names)),
        description="New Exa Snapshot results" if store.new else "Offline replay",
        notes=["Only selected links enter the feed. Exa estimates exclude model calls."],
        snapshot={
            "preview": False,
            "start": window[0].isoformat(),
            "end": window[-1].isoformat(),
            "queries": list(names),
            "requests": store.new + store.cached,
            "cached": store.cached,
            "new_requests": store.new,
            "estimated_usd": f"{store.spent:.3f}",
            "uncached_usd": f"{(store.new + store.cached) * AUTO_COST:.3f}",
        },
        searches={side: feed.stats() for side, feed in feeds.items()},
        history=history,
    )
    if report["expected"]:
        report["expected_events"] = labels["events"]
    return enrich(report)
