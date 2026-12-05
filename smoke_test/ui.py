"""Curses dashboard for the standalone smoke runner."""

import curses
import json
import os
from queue import Empty, Queue
from threading import Event, Thread
import textwrap

from .runner import Result, _execute


METHOD_COLORS = {"GET": 1, "POST": 2, "PUT": 3, "PATCH": 3, "DELETE": 4}
PASS_COLOR = 5
FAIL_COLOR = 6
MUTED_COLOR = 7


def _colors():
    if not curses.has_colors():
        return False
    try:
        curses.start_color()
        curses.use_default_colors()
        for number, foreground in (
            (1, curses.COLOR_CYAN), (2, curses.COLOR_GREEN),
            (3, curses.COLOR_YELLOW), (4, curses.COLOR_MAGENTA),
            (5, curses.COLOR_GREEN), (6, curses.COLOR_RED),
            (7, curses.COLOR_BLUE),
        ):
            curses.init_pair(number, foreground, -1)
        return True
    except curses.error:
        return False


def _style(number=0, bold=False, selected=False, colors=False):
    style = curses.color_pair(number) if colors and number else 0
    if bold:
        style |= curses.A_BOLD
    if selected:
        style |= curses.A_REVERSE
    return style


def _put(screen, row, column, value, style=0):
    height, width = screen.getmaxyx()
    if row < 0 or row >= height or column < 0 or column >= width - 1:
        return column
    value = str(value)
    limit = width - column - 1
    try:
        screen.addnstr(row, column, value, limit, style)
    except curses.error:
        pass  # A resize can happen between measuring and drawing.
    return column + min(len(value), limit)


def _bar(screen, row, style=0):
    width = screen.getmaxyx()[1]
    _put(screen, row, 0, " " * max(0, width - 1), style)


def _redact_error(error):
    detail = f"{type(error).__name__}: {error}"
    for key, value in os.environ.items():
        if value and len(value) >= 8 and any(word in key.upper() for word in ("SECRET", "TOKEN", "KEY", "PASSWORD")):
            detail = detail.replace(value, "[redacted]")
    return detail


def _worker(base_url, checks, before_each, indices, events, cancel):
    for index in indices:
        if cancel.is_set():
            break
        events.put(("active", index))
        try:
            result = _execute(base_url, checks[index], before_each)
        except Exception as error:
            result = Result(checks[index], None, False, _redact_error(error), "")
        events.put(("result", index, result))
    events.put(("done",))


def _response_lines(result, width):
    if result is None:
        return ["Press Enter to run this check, or a to run all checks."]
    lines = [result.detail, ""]
    if not result.body:
        lines.append("(empty response)")
    else:
        body = result.body[:200000]
        try:
            body = json.dumps(json.loads(body), indent=2, ensure_ascii=False)
        except (ValueError, TypeError):
            pass
        lines.extend(body.splitlines())
        if len(result.body) > 200000:
            lines.append("... response truncated for display")
    wrapped = []
    for line in lines:
        wrapped.extend(textwrap.wrap(line.expandtabs(4), width=max(1, width - 3),
                                     replace_whitespace=False, drop_whitespace=False) or [""])
    return wrapped


def _draw(screen, base_url, checks, results, selected, list_top, detail_scroll,
          notice, busy, active, completed, run_total, canceling, colors):
    screen.erase()
    height, width = screen.getmaxyx()
    if height < 1 or width < 2:
        screen.refresh()
        return 0, 0, 0

    passed = sum(result.passed for result in results.values())
    failed = len(results) - passed
    pending = len(checks) - len(results)
    _bar(screen, 0, curses.A_REVERSE | curses.A_BOLD)
    _put(screen, 0, 1, "SMOKE TEST", curses.A_REVERSE | curses.A_BOLD)
    row = 1
    if height > 4 or not notice:
        _put(screen, row, 1, base_url, _style(MUTED_COLOR, colors=colors))
        row += 1
    if notice:
        notice_lines = textwrap.wrap(notice, width=max(1, width - 3)) or [notice]
        for line in notice_lines[:3 if height >= 12 else 1]:
            _bar(screen, row, _style(3, bold=True, colors=colors))
            _put(screen, row, 1, line, _style(3, bold=True, colors=colors))
            row += 1
    _put(screen, row, 1, f"{passed} PASS", _style(PASS_COLOR, bold=True, colors=colors))
    x = 9
    _put(screen, row, x, f"{failed} FAIL", _style(FAIL_COLOR, bold=True, colors=colors))
    _put(screen, row, x + 10, f"{pending} PENDING", _style(MUTED_COLOR, colors=colors))
    row += 1

    methods = list(dict.fromkeys(check.method.upper() for check in checks))
    x = _put(screen, row, 1, "COVERAGE  ", curses.A_BOLD)
    for method in methods:
        total = sum(check.method.upper() == method for check in checks)
        done = sum(checks[index].method.upper() == method for index in results)
        label = f"{method} {done}/{total}  "
        x = _put(screen, row, x, label, _style(METHOD_COLORS.get(method, 0), bold=True, colors=colors))
    row += 1

    if busy:
        label = "Stopping after current check" if canceling else f"RUNNING {completed}/{run_total}"
        if active is not None and not canceling:
            label += f"  {checks[active].method.upper()} {checks[active].path}"
        _put(screen, row, 1, label, _style(3, bold=True, colors=colors))
        row += 1
    elif height >= 12:
        _put(screen, row, 1, "READY", _style(MUTED_COLOR, bold=True, colors=colors))
        row += 1

    footer = height - 1
    _bar(screen, footer, curses.A_REVERSE)
    help_text = "j/k select  Enter run  a all  [/] response  q quit"
    if width < 48:
        help_text = "j/k  Enter  a all  [/]  q"
    _put(screen, footer, 1, help_text, curses.A_REVERSE)

    if row >= footer:
        screen.refresh()
        return 0, 0, 0
    _put(screen, row, 1, f"CHECKS  {len(checks)}", curses.A_BOLD)
    row += 1
    available = max(0, footer - row)
    list_height = min(len(checks), max(1, (available - 2) // 2)) if available else 0
    list_top = min(max(0, list_top), max(0, len(checks) - list_height))
    if selected < list_top:
        list_top = selected
    elif selected >= list_top + list_height and list_height:
        list_top = selected - list_height + 1

    for offset in range(list_height):
        index = list_top + offset
        check = checks[index]
        result = results.get(index)
        is_selected = index == selected
        style = _style(selected=is_selected)
        if is_selected:
            _bar(screen, row + offset, style)
        x = _put(screen, row + offset, 1, ">" if is_selected else " ", style)
        x = _put(screen, row + offset, x + 1, f"{check.method.upper():<7}",
                 _style(METHOD_COLORS.get(check.method.upper(), 0), bold=True,
                        selected=is_selected, colors=colors))
        if busy and active == index:
            marker, color = "RUN", 3
        elif result:
            marker, color = ("PASS", PASS_COLOR) if result.passed else ("FAIL", FAIL_COLOR)
        else:
            marker, color = ("WAIT", MUTED_COLOR)
        x = _put(screen, row + offset, x, f"{marker:<5}",
                 _style(color, bold=True, selected=is_selected, colors=colors))
        code = str(result.status) if result and result.status is not None else "---"
        x = _put(screen, row + offset, x, f"{code:<4}", style)
        _put(screen, row + offset, x, check.path, style)

    detail_row = row + list_height
    if detail_row < footer:
        _put(screen, detail_row, 1, "RESPONSE  " + checks[selected].name,
             curses.A_BOLD)
        detail_row += 1
    detail_height = max(0, footer - detail_row)
    result = results.get(selected)
    lines = _response_lines(result, width)
    if busy and active == selected and result is None:
        lines = ["Running request and fixture setup..."]
    detail_scroll = min(max(0, detail_scroll), max(0, len(lines) - detail_height))
    for offset, line in enumerate(lines[detail_scroll:detail_scroll + detail_height]):
        color = FAIL_COLOR if result and not result.passed and offset == 0 and detail_scroll == 0 else 0
        _put(screen, detail_row + offset, 1, line, _style(color, colors=colors))
    screen.refresh()
    return list_top, detail_height, max(0, len(lines) - detail_height)


def _batch_report(results, width):
    lines = []
    for number, result in enumerate(results, 1):
        check = result.check
        status = f"HTTP {result.status}" if result.status else "No HTTP response"
        outcome = "PASS" if result.passed else "FAIL"
        heading = f"{number}. {outcome}  {check.method} {check.path}  {status}"
        lines.extend(textwrap.wrap(heading, width))
        if not result.passed:
            lines.extend(textwrap.wrap(result.detail, width))
        message = result.body.strip()
        try:
            data = json.loads(message)
        except ValueError:
            data = None
        if isinstance(data, dict):
            for key in ("message", "error", "detail"):
                if isinstance(data.get(key), str) and data[key]:
                    message = data[key]
                    break
        if len(message) > 2000:
            message = message[:2000] + " … (truncated)"
        for line in message.splitlines():
            lines.extend(textwrap.wrap(line, width) or [""])
        lines.append("")
    passed = sum(result.passed for result in results)
    lines.extend(textwrap.wrap(
        f"Ran {len(results)} checks in sequence. {passed} passed, {len(results) - passed} failed.", width))
    return lines


def _show_batch_report(screen, results):
    top = 0
    last_width = None
    while True:
        height, width = screen.getmaxyx()
        if width != last_width:
            lines = _batch_report(results, max(1, width - 3))
            last_width = width
        page = max(1, height - 2)
        end = max(0, len(lines) - page)
        top = min(max(0, top), end)
        screen.erase()
        _put(screen, 0, 1, "RUN ALL REPORT", curses.A_BOLD)
        for row, line in enumerate(lines[top:top + page], 1):
            _put(screen, row, 1, line)
        _put(screen, height - 1, 1, "Enter back  ↑/↓ scroll  PgUp/PgDn page  q quit", curses.A_REVERSE)
        screen.refresh()
        key = screen.getch()
        if key == ord("q"):
            return True
        if key in (27, 10, 13, curses.KEY_ENTER):
            return False
        if key in (curses.KEY_DOWN, ord("j")):
            top += 1
        elif key in (curses.KEY_UP, ord("k")):
            top -= 1
        elif key in (curses.KEY_NPAGE, ord("]")):
            top += page
        elif key in (curses.KEY_PPAGE, ord("[")):
            top -= page
        elif key == curses.KEY_END:
            top = end
        elif key == curses.KEY_HOME:
            top = 0


def tui(screen, base_url, checks, before_each, notice=None):
    """Display checks and execute them without blocking terminal redraws."""
    try:
        curses.curs_set(0)
    except curses.error:
        pass
    colors = _colors()
    screen.keypad(True)
    screen.timeout(100)
    selected = 0
    list_top = 0
    detail_scroll = 0
    results = {}
    events = Queue()
    cancel = Event()
    busy = False
    canceling = False
    active = None
    completed = 0
    run_total = 0
    batch_requested = False

    while True:
        try:
            while True:
                event = events.get_nowait()
                if event[0] == "active":
                    active = event[1]
                    results.pop(active, None)
                    if run_total > 1:
                        selected = active
                        detail_scroll = 0
                elif event[0] == "result":
                    results[event[1]] = event[2]
                    completed += 1
                    active = None
                else:
                    busy = False
                    active = None
                    if canceling:
                        return
                    if batch_requested:
                        ordered = [results[index] for index in range(len(checks))]
                        if _show_batch_report(screen, ordered):
                            return
        except Empty:
            pass

        list_top, detail_height, max_scroll = _draw(
            screen, base_url, checks, results, selected, list_top, detail_scroll,
            notice, busy, active, completed, run_total, canceling, colors,
        )
        detail_scroll = min(detail_scroll, max_scroll)
        key = screen.getch()
        if key in (ord("q"), 27):
            if not busy:
                return
            cancel.set()
            canceling = True
        elif key in (curses.KEY_DOWN, ord("j")):
            selected = min(len(checks) - 1, selected + 1)
            detail_scroll = 0
        elif key in (curses.KEY_UP, ord("k")):
            selected = max(0, selected - 1)
            detail_scroll = 0
        elif key in (ord("["), curses.KEY_PPAGE):
            detail_scroll = max(0, detail_scroll - max(1, detail_height))
        elif key in (ord("]"), curses.KEY_NPAGE):
            detail_scroll = min(max_scroll, detail_scroll + max(1, detail_height))
        elif not busy and key in (ord("a"), ord("A"), 10, 13, curses.KEY_ENTER):
            batch_requested = key in (ord("a"), ord("A"))
            indices = list(range(len(checks))) if batch_requested else [selected]
            cancel.clear()
            canceling = False
            busy = True
            active = None
            completed = 0
            run_total = len(indices)
            Thread(target=_worker, args=(base_url, checks, before_each, indices, events, cancel),
                   daemon=True).start()
