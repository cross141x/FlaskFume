"""Production Textual dashboard for FlaskFUME."""

from __future__ import annotations

import json
import os
from pathlib import Path
import sys
from threading import Event


def _ensure_textual_path() -> None:
    try:
        import textual  # noqa: F401
        return
    except ImportError:
        pass
    roots = []
    if env_root := os.environ.get("FLASKFUME_ROOT"):
        roots.append(Path(env_root))
    roots.append(Path(__file__).resolve().parent.parent)
    for root in roots:
        for site in sorted(root.glob(".venv/lib/python*/site-packages")):
            site_str = str(site)
            if site_str not in sys.path:
                sys.path.append(site_str)


_ensure_textual_path()

from rich.console import Group  # noqa: E402
from rich.syntax import Syntax  # noqa: E402
from rich.text import Text  # noqa: E402
from textual import work  # noqa: E402
from textual.app import App, ComposeResult  # noqa: E402
from textual.binding import Binding  # noqa: E402
from textual.containers import Horizontal, Vertical, VerticalScroll  # noqa: E402
from textual.screen import Screen  # noqa: E402
from textual.widgets import ListItem, ListView, Static  # noqa: E402

from .runner import Result, _execute  # noqa: E402


BG_COLOR = "#111820"
ACCENT = "#00e5a0"
BORDER_MUTED = "#4a5d73"
TEXT_MUTED = "#7c93ad"
FAIL_RED = "#f87171"
WARN_AMBER = "#fbbf24"
SELECT_BG = "#1c4a46"

METHOD_HEX = {
    "GET": "#38bdf8",
    "POST": "#00e5a0",
    "PATCH": "#f8fafc",
    "PUT": "#f8fafc",
    "DELETE": "#f43f5e",
}


def _redact_error(error: Exception) -> str:
    detail = f"{type(error).__name__}: {error}"
    for key, value in os.environ.items():
        if value and len(value) >= 8 and any(w in key.upper() for w in ("SECRET", "TOKEN", "KEY", "PASSWORD")):
            detail = detail.replace(value, "[redacted]")
    return detail


def _format_body(body: str) -> tuple[str, bool]:
    """Return (formatted_text, is_json)."""
    if not body:
        return ("(empty response)", False)
    clipped = body[:200000]
    try:
        parsed = json.loads(clipped)
        formatted = json.dumps(parsed, indent=2, ensure_ascii=False)
        if len(body) > 200000:
            formatted += "\n... response truncated for display"
        return (formatted, True)
    except (ValueError, TypeError):
        if len(body) > 200000:
            clipped += "\n... response truncated for display"
        return (clipped, False)


def _keycap_line(pairs: list[tuple[str, str]], width: int) -> Text:
    """Render styled keycaps with adaptive spacing."""
    compact = width < 46
    gap = "   " if width >= 66 else ("  " if width >= 52 else " ")
    text = Text()
    for idx, (key, action) in enumerate(pairs):
        text.append(f" {key} ", style="bold #111820 on #e2e8f0")
        if not compact:
            text.append(f" {action}", style=TEXT_MUTED)
        if idx < len(pairs) - 1:
            text.append(gap)
    return text


def _build_check_row_text(check, result: Result | None, selected: bool, running: bool) -> Text:
    line = Text(no_wrap=True, overflow="ellipsis")
    cursor = "> " if selected else "  "
    text_style = "bold #f8fafc" if selected else "#e2e8f0"
    line.append(cursor, style=f"bold {ACCENT}" if selected else text_style)
    line.append(f"{check.method.upper():<7}", style=text_style)

    if result is not None:
        if result.passed:
            line.append(" PASS ", style="bold #0d151c on #00e5a0")
        else:
            line.append(" FAIL ", style="bold #0d151c on #f87171")
    elif running:
        line.append(" RUN  ", style="bold #0d151c on #fbbf24")
    else:
        line.append(" WAIT ", style=f"bold {TEXT_MUTED}")

    code = str(result.status) if result and result.status is not None else "---"
    line.append(f"  {code:>3}  ", style=text_style)
    line.append(check.path, style=text_style)
    return line


class CheckRow(ListItem):
    """Single endpoint check row inside the CHECKS panel."""

    def __init__(self, index: int, check) -> None:
        super().__init__()
        self.check_index = index
        self.check = check
        self._label = Static("", classes="check-row-label")

    def compose(self) -> ComposeResult:
        yield self._label

    def update_row(self, result: Result | None, selected: bool, running: bool) -> None:
        self.set_class(selected, "is-selected")
        self._label.update(_build_check_row_text(self.check, result, selected, running))


class BatchReportScreen(Screen[bool]):
    """Full-screen Run All Report with pretty-printed JSON and smooth scrolling."""

    BINDINGS = [
        Binding("enter", "back", "Back", show=False),
        Binding("escape", "back", "Back", show=False),
        Binding("q", "quit_app", "Quit", show=False),
        Binding("j", "scroll_down", "Down", show=False),
        Binding("down", "scroll_down", "Down", show=False),
        Binding("k", "scroll_up", "Up", show=False),
        Binding("up", "scroll_up", "Up", show=False),
        Binding("]", "page_down", "Page Down", show=False),
        Binding("pagedown", "page_down", "Page Down", show=False),
        Binding("[", "page_up", "Page Up", show=False),
        Binding("pageup", "page_up", "Page Up", show=False),
    ]

    def __init__(self, results: list[Result]) -> None:
        super().__init__()
        self.results = results

    def compose(self) -> ComposeResult:
        box = Vertical(id="report-box")
        box.border_title = " RUN ALL REPORT "
        with box:
            yield Static(id="report-summary")
            with VerticalScroll(id="report-scroll"):
                yield Static(id="report-content")
        yield Static(id="report-footer")

    def on_mount(self) -> None:
        passed = sum(r.passed for r in self.results)
        failed = len(self.results) - passed
        summary = Text()
        summary.append(f"Ran {len(self.results)} checks in sequence   ", style="bold #f8fafc")
        summary.append(f"{passed} PASS", style=f"bold {ACCENT}")
        summary.append("   ")
        summary.append(f"{failed} FAIL", style=f"bold {FAIL_RED}")
        self.query_one("#report-summary", Static).update(summary)

        renderables = []
        for idx, res in enumerate(self.results, 1):
            heading = Text()
            heading.append(f"{idx:>2}. ", style=f"bold {TEXT_MUTED}")
            if res.passed:
                heading.append(" PASS ", style="bold #0d151c on #00e5a0")
            else:
                heading.append(" FAIL ", style="bold #0d151c on #f87171")
            heading.append(f"  {res.check.method.upper():<6} {res.check.path}  ", style="bold #f8fafc")
            if res.status is not None:
                pill_style = "bold #0d151c on #00e5a0" if res.passed else "bold #0d151c on #f87171"
                heading.append(f" HTTP {res.status} ", style=pill_style)
            else:
                heading.append(" NO HTTP ", style="bold #0d151c on #f87171")
            renderables.append(heading)

            if not res.passed and res.detail:
                renderables.append(Text(f"    {res.detail}", style=f"bold {FAIL_RED}"))

            body = res.body.strip()
            if body:
                formatted, is_json = _format_body(body)
                if len(formatted) > 2500:
                    formatted = formatted[:2500] + "\n... (truncated)"
                if is_json:
                    renderables.append(
                        Syntax(
                            formatted,
                            "json",
                            theme="monokai",
                            line_numbers=False,
                            background_color=BG_COLOR,
                            word_wrap=True,
                            padding=(0, 4),
                        )
                    )
                else:
                    renderables.append(Text(f"    {formatted}", style="#cbd5e1"))
            renderables.append(Text(""))

        self.query_one("#report-content", Static).update(Group(*renderables))
        self._update_footer()

    def on_resize(self) -> None:
        self._update_footer()

    def _update_footer(self) -> None:
        controls = [("Enter", "back"), ("↑/↓", "scroll"), ("PgUp/PgDn", "page"), ("q", "quit")]
        self.query_one("#report-footer", Static).update(_keycap_line(controls, self.size.width))

    def action_back(self) -> None:
        self.dismiss(False)

    def action_quit_app(self) -> None:
        self.dismiss(True)

    def action_scroll_down(self) -> None:
        self.query_one("#report-scroll", VerticalScroll).scroll_down(animate=False)

    def action_scroll_up(self) -> None:
        self.query_one("#report-scroll", VerticalScroll).scroll_up(animate=False)

    def action_page_down(self) -> None:
        self.query_one("#report-scroll", VerticalScroll).scroll_page_down(animate=False)

    def action_page_up(self) -> None:
        self.query_one("#report-scroll", VerticalScroll).scroll_page_up(animate=False)


class FlaskFumeApp(App[None]):
    """Responsive FlaskFUME TUI supporting wide side-by-side and slim vertical splits."""

    CSS = """
    Screen {
        background: #111820;
        color: #e2e8f0;
        layout: vertical;
        padding: 0 1;
    }

    #header-box {
        border: round #4a5d73;
        border-title-align: left;
        border-title-color: #0d151c;
        border-title-background: #00e5a0;
        border-title-style: bold;
        background: #111820;
        height: 3;
        padding: 0 1;
        margin-bottom: 1;
    }

    Screen.slim #header-box {
        height: 4;
    }

    #header-top {
        height: 1;
        width: 100%;
    }

    #url-label {
        width: 1fr;
        color: #00e5a0;
    }

    #header-right {
        width: auto;
        content-align: right middle;
    }

    #header-counts-slim {
        display: none;
        height: 1;
        width: 100%;
    }

    Screen.slim #header-counts-slim {
        display: block;
    }

    #coverage-box {
        border: round #4a5d73;
        border-title-align: left;
        border-title-color: #7c93ad;
        border-title-style: bold;
        background: #111820;
        height: auto;
        padding: 0 1;
        margin-bottom: 1;
    }

    #notice-bar {
        display: none;
        height: auto;
        color: #fbbf24;
        text-style: bold;
        padding: 0 1;
        margin-bottom: 1;
    }

    #notice-bar.visible {
        display: block;
    }

    #workspace {
        layout: horizontal;
        height: 1fr;
        width: 100%;
    }

    Screen.slim #workspace {
        layout: vertical;
    }

    #checks-box {
        border: round #00e5a0;
        border-title-align: left;
        border-title-color: #00e5a0;
        border-title-style: bold;
        background: #111820;
        width: 1fr;
        height: 1fr;
        padding: 0 1;
        margin-right: 1;
    }

    Screen.slim #checks-box {
        width: 100%;
        height: auto;
        max-height: 55%;
        margin-right: 0;
        margin-bottom: 1;
    }

    #checks-list {
        background: #111820;
        border: none;
        height: 1fr;
        scrollbar-size: 1 1;
        scrollbar-color: #3b4b5c;
        scrollbar-background: #111820;
    }

    Screen.slim #checks-list {
        height: auto;
        max-height: 12;
    }

    CheckRow {
        background: #111820;
        padding: 0 1;
        height: 1;
    }

    CheckRow:hover {
        background: #182736;
    }

    CheckRow.is-selected {
        background: #1c4a46;
    }

    #checks-list > ListItem.--highlight {
        background: #1c4a46;
    }

    .check-row-label {
        width: 100%;
        height: 1;
    }

    #response-box {
        border: round #4a5d73;
        border-title-align: left;
        border-title-color: #7c93ad;
        border-title-style: bold;
        background: #111820;
        width: 1fr;
        height: 1fr;
        padding: 0 1;
    }

    Screen.slim #response-box {
        width: 100%;
        height: 1fr;
    }

    #response-header {
        height: 2;
        width: 100%;
        border-bottom: solid #2a3848;
        padding: 0 1;
    }

    #response-route {
        width: 1fr;
        color: #f8fafc;
        text-style: bold;
    }

    #response-badge {
        width: auto;
        content-align: right middle;
    }

    #response-scroll {
        height: 1fr;
        width: 100%;
        padding: 1 0 0 0;
        background: #111820;
        scrollbar-size: 1 1;
        scrollbar-color: #3b4b5c;
        scrollbar-background: #111820;
    }

    #response-body {
        width: 100%;
    }

    #footer-bar {
        height: 1;
        width: 100%;
        margin-top: 1;
        background: #111820;
    }

    #report-box {
        border: round #00e5a0;
        border-title-align: left;
        border-title-color: #0d151c;
        border-title-background: #00e5a0;
        border-title-style: bold;
        background: #111820;
        height: 1fr;
        padding: 0 1;
    }

    #report-summary {
        height: 2;
        border-bottom: solid #2a3848;
        padding: 0 1;
    }

    #report-scroll {
        height: 1fr;
        padding: 1 0 0 0;
        background: #111820;
        scrollbar-size: 1 1;
        scrollbar-color: #3b4b5c;
        scrollbar-background: #111820;
    }

    #report-footer {
        height: 1;
        margin-top: 1;
        background: #111820;
    }
    """

    BINDINGS = [
        Binding("j", "cursor_down", "Next", show=False),
        Binding("down", "cursor_down", "Next", show=False),
        Binding("k", "cursor_up", "Prev", show=False),
        Binding("up", "cursor_up", "Prev", show=False),
        Binding("enter", "run_selected", "Run", show=False),
        Binding("a", "run_all", "Run All", show=False),
        Binding("A", "run_all", "Run All", show=False),
        Binding("[", "response_up", "Page Up", show=False),
        Binding("pageup", "response_up", "Page Up", show=False),
        Binding("]", "response_down", "Page Down", show=False),
        Binding("pagedown", "response_down", "Page Down", show=False),
        Binding("q", "quit_or_cancel", "Quit", show=False),
        Binding("escape", "quit_or_cancel", "Quit", show=False),
    ]

    def __init__(self, base_url: str, checks, before_each, notice: str | None = None) -> None:
        super().__init__()
        self.base_url = base_url
        self.checks = list(checks)
        self.before_each = before_each
        self.notice = notice
        self.results: dict[int, Result] = {}
        self.selected_index = 0
        self.busy = False
        self.canceling = False
        self.active_index: int | None = None
        self.completed = 0
        self.run_total = 0
        self._cancel_event = Event()
        self._rows: list[CheckRow] = []

    def compose(self) -> ComposeResult:
        header = Vertical(id="header-box")
        header.border_title = " FlaskFUME "
        with header:
            with Horizontal(id="header-top"):
                yield Static(self.base_url, id="url-label")
                yield Static(id="header-right")
            yield Static(id="header-counts-slim")

        coverage = Vertical(id="coverage-box")
        coverage.border_title = " COVERAGE "
        with coverage:
            yield Static(id="coverage-body")

        yield Static(self.notice or "", id="notice-bar", classes="visible" if self.notice else "")

        with Vertical(id="workspace"):
            checks_box = Vertical(id="checks-box")
            checks_box.border_title = f" CHECKS ({len(self.checks)}) "
            with checks_box:
                self._rows = [CheckRow(i, c) for i, c in enumerate(self.checks)]
                yield ListView(*self._rows, id="checks-list")

            response_box = Vertical(id="response-box")
            response_box.border_title = " RESPONSE "
            with response_box:
                with Horizontal(id="response-header"):
                    yield Static(id="response-route")
                    yield Static(id="response-badge")
                with VerticalScroll(id="response-scroll"):
                    yield Static(id="response-body")

        yield Static(id="footer-bar")

    def on_mount(self) -> None:
        self._apply_responsive_mode()
        self._refresh_all()
        list_view = self.query_one("#checks-list", ListView)
        if self.checks:
            list_view.index = 0
        list_view.focus()

    def on_resize(self) -> None:
        self._apply_responsive_mode()
        self._refresh_header()
        self._refresh_coverage()
        self._refresh_footer()

    def _is_slim(self) -> bool:
        return self.size.width < 88

    def _apply_responsive_mode(self) -> None:
        self.screen.set_class(self._is_slim(), "slim")

    def _refresh_all(self) -> None:
        self._refresh_header()
        self._refresh_coverage()
        self._refresh_rows()
        self._refresh_response()
        self._refresh_footer()

    def _refresh_header(self) -> None:
        passed = sum(r.passed for r in self.results.values())
        failed = len(self.results) - passed
        pending = len(self.checks) - len(self.results)

        if self.busy:
            if self.canceling:
                state_text, state_style = "● STOPPING", f"bold {WARN_AMBER}"
            else:
                state_text, state_style = f"● RUNNING {self.completed}/{self.run_total}", f"bold {WARN_AMBER}"
        else:
            state_text, state_style = "● READY", f"bold {ACCENT}"

        counts = Text()
        counts.append(f"{passed} PASS", style=f"bold {ACCENT}")
        counts.append("   ")
        counts.append(f"{failed} FAIL", style=f"bold {FAIL_RED}")
        counts.append("   ")
        counts.append(f"{pending} PENDING", style=TEXT_MUTED)

        if self._is_slim():
            self.query_one("#header-right", Static).update(Text(state_text, style=state_style))
            self.query_one("#header-counts-slim", Static).update(counts)
        else:
            combined = Text()
            combined.append(state_text, style=state_style)
            combined.append("   ")
            combined.append_text(counts)
            self.query_one("#header-right", Static).update(combined)

    def _refresh_coverage(self) -> None:
        methods = list(dict.fromkeys(c.method.upper() for c in self.checks))
        items = []
        for method in methods:
            indices = [i for i, c in enumerate(self.checks) if c.method.upper() == method]
            done = sum(i in self.results for i in indices)
            items.append((f"{method} {done}/{len(indices)}", METHOD_HEX.get(method, "#f8fafc")))

        inner_w = max(20, self.size.width - 8)
        single_len = sum(len(lbl) for lbl, _ in items) + 3 * max(0, len(items) - 1)
        if single_len <= inner_w or len(items) < 4:
            rows = [items]
        else:
            mid = (len(items) + 1) // 2
            rows = [items[:mid], items[mid:]]

        out = Text()
        for r_idx, row_items in enumerate(rows):
            if r_idx > 0:
                out.append("\n")
            for idx, (label, color) in enumerate(row_items):
                out.append(label, style=f"bold {color}")
                if idx < len(row_items) - 1:
                    out.append("   ")
        self.query_one("#coverage-body", Static).update(out)

    def _refresh_rows(self) -> None:
        for i, row in enumerate(self._rows):
            row.update_row(
                self.results.get(i),
                selected=(i == self.selected_index),
                running=(self.busy and self.active_index == i),
            )

    def _refresh_response(self) -> None:
        if not self.checks:
            return
        check = self.checks[self.selected_index]
        result = self.results.get(self.selected_index)

        self.query_one("#response-route", Static).update(check.name)

        badge = Text()
        if result is not None and result.status is not None:
            pill_style = "bold #0d151c on #00e5a0" if result.passed else "bold #0d151c on #f87171"
            badge.append(f" HTTP {result.status} ", style=pill_style)
        elif self.busy and self.active_index == self.selected_index:
            badge.append(" RUNNING ", style="bold #0d151c on #fbbf24")
        self.query_one("#response-badge", Static).update(badge)

        body_widget = self.query_one("#response-body", Static)
        if self.busy and self.active_index == self.selected_index and result is None:
            body_widget.update(Text("Running request…", style=f"bold {WARN_AMBER}"))
            return
        if result is None:
            body_widget.update(
                Text("Press Enter to run this check, or a to run all checks.", style=TEXT_MUTED)
            )
            return

        parts = []
        if not result.passed and result.detail:
            parts.append(Text(result.detail, style=f"bold {FAIL_RED}"))
            if result.body:
                parts.append(Text(""))

        formatted, is_json = _format_body(result.body)
        if is_json:
            parts.append(
                Syntax(
                    formatted,
                    "json",
                    theme="monokai",
                    line_numbers=True,
                    background_color=BG_COLOR,
                    word_wrap=True,
                )
            )
        else:
            parts.append(Text(formatted, style="#cbd5e1"))

        body_widget.update(Group(*parts) if len(parts) > 1 else parts[0])

    def _refresh_footer(self) -> None:
        controls = [("j/k", "select"), ("Enter", "run"), ("a", "all"), ("[/]", "response"), ("q", "quit")]
        self.query_one("#footer-bar", Static).update(_keycap_line(controls, self.size.width))

    def on_list_view_highlighted(self, event: ListView.Highlighted) -> None:
        if isinstance(event.item, CheckRow):
            self.selected_index = event.item.check_index
            self._refresh_rows()
            self._refresh_response()
            self.query_one("#response-scroll", VerticalScroll).scroll_home(animate=False)

    def on_list_view_selected(self, event: ListView.Selected) -> None:
        if isinstance(event.item, CheckRow):
            self.selected_index = event.item.check_index
            self.action_run_selected()

    def action_cursor_down(self) -> None:
        if not self.checks:
            return
        self.selected_index = min(len(self.checks) - 1, self.selected_index + 1)
        self.query_one("#checks-list", ListView).index = self.selected_index
        self._refresh_rows()
        self._refresh_response()

    def action_cursor_up(self) -> None:
        if not self.checks:
            return
        self.selected_index = max(0, self.selected_index - 1)
        self.query_one("#checks-list", ListView).index = self.selected_index
        self._refresh_rows()
        self._refresh_response()

    def action_response_down(self) -> None:
        self.query_one("#response-scroll", VerticalScroll).scroll_page_down(animate=False)

    def action_response_up(self) -> None:
        self.query_one("#response-scroll", VerticalScroll).scroll_page_up(animate=False)

    def action_quit_or_cancel(self) -> None:
        if not self.busy:
            self.exit()
            return
        self._cancel_event.set()
        self.canceling = True
        self._refresh_header()

    def action_run_selected(self) -> None:
        if self.busy or not self.checks:
            return
        self._start_run([self.selected_index], batch=False)

    def action_run_all(self) -> None:
        if self.busy or not self.checks:
            return
        self._start_run(list(range(len(self.checks))), batch=True)

    def _start_run(self, indices: list[int], batch: bool) -> None:
        self._cancel_event.clear()
        self.busy = True
        self.canceling = False
        self.active_index = None
        self.completed = 0
        self.run_total = len(indices)
        self._refresh_all()
        self._run_checks_worker(indices, batch)

    @work(thread=True)
    def _run_checks_worker(self, indices: list[int], batch: bool) -> None:
        for index in indices:
            if self._cancel_event.is_set():
                break
            self.call_from_thread(self._on_check_started, index, batch)
            try:
                result = _execute(self.base_url, self.checks[index], self.before_each)
            except Exception as error:
                result = Result(self.checks[index], None, False, _redact_error(error), "")
            self.call_from_thread(self._on_check_finished, index, result)
        self.call_from_thread(self._on_run_complete, batch)

    def _on_check_started(self, index: int, batch: bool) -> None:
        self.active_index = index
        self.results.pop(index, None)
        if batch:
            self.selected_index = index
            self.query_one("#checks-list", ListView).index = index
        self._refresh_all()

    def _on_check_finished(self, index: int, result: Result) -> None:
        self.results[index] = result
        self.completed += 1
        self.active_index = None
        self._refresh_all()

    def _on_run_complete(self, batch: bool) -> None:
        self.busy = False
        self.active_index = None
        if self.canceling:
            self.exit()
            return
        self._refresh_all()
        if batch:
            ordered = [self.results[i] for i in range(len(self.checks)) if i in self.results]
            self.push_screen(BatchReportScreen(ordered), self._on_report_closed)

    def _on_report_closed(self, should_quit: bool | None) -> None:
        if should_quit:
            self.exit()


def run_tui(base_url: str, checks, before_each, notice: str | None = None) -> None:
    """Launch the FlaskFUME Textual dashboard."""
    FlaskFumeApp(base_url, checks, before_each, notice=notice).run()
