"""`genesis explore` command."""

from __future__ import annotations

from typing import Any

from genesis_core import explorer
from genesis_core.adapters import create_chat_adapter


def _summarizer(messages: list[dict[str, str]]) -> str:
    return create_chat_adapter().chat(messages)


def run_explore(args: Any, engine: explorer.ExplorerEngine | None = None, out=print) -> int:
    engine = engine or explorer.ExplorerEngine(summarizer=_summarizer)
    engine.ensure_default_topics()
    try:
        if args.pause or args.resume:
            explorer.set_paused(bool(args.pause))
            out("Background research paused." if args.pause else "Background research resumed.")
            return 0
        if args.approve or args.reject:
            result = engine.decide(args.approve or args.reject, approve=bool(args.approve))
            out(f"Note {result['id']} {result['status']}.")
            return 0
        if args.once:
            topic = engine.due_topic()
            if topic is None:
                out("Nothing is due yet (minimum gap between runs).")
                return 0
            result = engine.run_topic(topic["id"])
            out(f"Researched “{topic['title']}”: {result['sources']} sources" + (f", note {result['inbox']} waiting for review." if result["inbox"] else "."))
            return 0
        if args.inbox:
            notes = engine.inbox()
            if not notes:
                out("The inbox is empty.")
            for note in notes:
                out(f"\n[{note['id']}] {note['title']}\n{note['summary']}")
                for s in note["sources"]:
                    out(f"  [{s['n']}] {s['url']}")
                out(f"  approve: genesis explore --approve {note['id']}   reject: --reject {note['id']}")
            return 0
        if args.audit:
            for row in engine.audit.list(30):
                out(f"{row['created_at'][:19]}  {row['actor']:<9} {row['action']:<16} {row['status']:<8} {row['target']} {row['detail']}".rstrip())
            return 0
    except (explorer.ExplorerError, explorer.Cancelled) as exc:
        out(f"Explorer: {exc}")
        return 1
    budgets = explorer.explorer_budgets()
    state = "on" if explorer.explorer_enabled() else "off (choose the Explorer autonomy level to enable it)"
    out(f"Explorer is {state}. Runs today: {engine.runs_today()}/{budgets['max_runs_per_day']}.")
    for topic in engine.list_topics():
        out(f"  [{'x' if topic['enabled'] else ' '}] {topic['title']} ({topic['kind']}; {'+'.join(topic['sources'])}) last: {topic['last_run_at'] or 'never'}")
    out(f"Pending notes: {len(engine.inbox())}. Try --inbox, --once, --audit.")
    return 0
