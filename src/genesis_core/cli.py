"""Command-line interface for GENESIS CORE."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from genesis_core import __version__
from genesis_core.config import get_search_settings, read_settings, set_model, set_search_settings
from genesis_core.hardware import format_bytes, inspect_hardware
from genesis_core.models import discover_runtimes
from genesis_core.onboarding import (
    print_welcome,
    recommend_models,
    resource_profile,
    run_first_start_if_needed,
    run_setup,
)

DEFAULT_HOME = Path(os.environ.get("GENESIS_HOME", Path.home() / ".genesis"))


def _print_hardware() -> None:
    data = inspect_hardware()
    print("GENESIS CORE — SYSTEM DIAGNOSTICS")
    print(f"Platform:          {data['system']} {data['release']} ({data['machine']})")
    print(f"Python:            {data['python']}")
    print(f"Logical CPUs:      {data['cpu_logical'] or 'unknown'}")
    print(f"RAM total:         {format_bytes(data['memory_total_bytes'])}")
    print(f"RAM available:     {format_bytes(data['memory_available_bytes'])}")
    print(f"Disk total:        {format_bytes(data['disk_total_bytes'])}")
    print(f"Disk free:         {format_bytes(data['disk_free_bytes'])}")
    print(f"GENESIS home:      {DEFAULT_HOME}")
    if data["system"] != "Linux":
        print("Note: Linux is the first supported platform; other platforms are experimental.")


def _init() -> int:
    directories = [
        DEFAULT_HOME, DEFAULT_HOME / "config", DEFAULT_HOME / "data",
        DEFAULT_HOME / "memory", DEFAULT_HOME / "logs", DEFAULT_HOME / "workspace",
        DEFAULT_HOME / "extensions", DEFAULT_HOME / "checkpoints",
    ]
    for directory in directories:
        directory.mkdir(parents=True, exist_ok=True)
    config_file = DEFAULT_HOME / "config" / "settings.json"
    if not config_file.exists():
        config_file.write_text(json.dumps({
            "instance_name": "GENESIS", "autonomy_level": 1,
            "web_host": "127.0.0.1", "web_port": 8765,
            "permissions": {"network": False, "shell": False, "workspace_write": True,
                            "install_packages": False, "self_modify": False},
        }, indent=2) + "\n", encoding="utf-8")
    print(f"GENESIS workspace initialized at: {DEFAULT_HOME}")
    print(f"Configuration: {config_file}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="genesis",
        description="GENESIS CORE — local-first AI agent and evolution framework",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    subparsers = parser.add_subparsers(dest="command")
    launch = subparsers.add_parser("launch", help="open GENESIS (terminal app or web); this is the default")
    launch_mode = launch.add_mutually_exclusive_group()
    launch_mode.add_argument("--terminal", action="store_true", help="open the full-screen terminal app")
    launch_mode.add_argument("--web", action="store_true", help="open Studio in the browser")
    launch_mode.add_argument("--ask", action="store_true", help="ask which interface to use again")
    subparsers.add_parser("welcome", help="show the first-launch overview and detected resources")
    subparsers.add_parser("doctor", help="inspect host resources and runtime environment")
    subparsers.add_parser("init", help="create the local GENESIS data directory")
    subparsers.add_parser("setup", help="configure and optionally download a recommended local model")
    subparsers.add_parser("recommend", help="recommend local models for this machine")
    subparsers.add_parser("models", help="discover local model runtimes and available models")
    search = subparsers.add_parser("search", help="configure the optional web research provider")
    search_sub = search.add_subparsers(dest="search_action")
    search_sub.add_parser("show", help="show search provider configuration")
    search_set = search_sub.add_parser("set", help="select offline, DuckDuckGo, SearXNG or Brave search")
    search_set.add_argument("provider", choices=["offline", "duckduckgo", "searxng", "brave"])
    search_set.add_argument("--url", default="", help="SearXNG base URL (for example http://127.0.0.1:8080)")
    test = subparsers.add_parser("test", help="run local GENESIS diagnostics and self-tests")
    test.add_argument("--quick", action="store_true", help="run safe local self-tests (default)")
    test.add_argument("--full", action="store_true", help="also probe local model runtime endpoints")
    test.add_argument("--json-report", metavar="PATH", help="write a JSON diagnostic report")
    model = subparsers.add_parser("model", help="view or configure the primary model")
    model_sub = model.add_subparsers(dest="model_action")
    model_sub.add_parser("show", help="show the selected primary model")
    model_set = model_sub.add_parser("set", help="select the primary model")
    model_set.add_argument("provider", choices=["ollama", "llama_cpp", "lm_studio"])
    model_set.add_argument("name", help="model identifier reported by the provider")
    model_set.add_argument("--url", help="custom provider base URL")
    link = subparsers.add_parser("link", help="use your computer's model from your phone on the same Wi-Fi")
    link_sub = link.add_subparsers(dest="link_action", required=True)
    link_host = link_sub.add_parser("host", help="on the computer: share a downloaded model")
    link_host.add_argument("--model", help="GGUF file name or path (default: your selected model)")
    link_host.add_argument("--port", type=int, default=8777)
    link_join = link_sub.add_parser("join", help="on the phone: connect to the computer")
    link_join.add_argument("url", help="address printed by `genesis link host`")
    link_join.add_argument("key", help="key printed by `genesis link host`")
    link_sub.add_parser("off", help="forget the link and restore your earlier model")
    explore = subparsers.add_parser("explore", help="Explorer: research trends and language while idle, review the inbox")
    explore.add_argument("--once", action="store_true", help="research the next due topic now")
    explore.add_argument("--inbox", action="store_true", help="list notes waiting for your review")
    explore.add_argument("--approve", metavar="ID", help="approve a note into the Library")
    explore.add_argument("--reject", metavar="ID", help="reject a note")
    explore.add_argument("--audit", action="store_true", help="show what GENESIS did on its own")
    explore.add_argument("--pause", action="store_true", help="pause background research")
    explore.add_argument("--resume", action="store_true", help="resume background research")
    provision = subparsers.add_parser("provision", help="install or start every tool GENESIS uses")
    provision.add_argument("--check", action="store_true", help="only report what is missing")
    provision.add_argument("--no-searxng", action="store_true", help="skip the Docker-based search engine")
    subparsers.add_parser("tui", help="open the interactive GENESIS terminal workspace")
    serve = subparsers.add_parser("studio", aliases=["serve"], help="open GENESIS Studio in your browser")
    serve.add_argument("--host", default="127.0.0.1", help="bind address (default: localhost only)")
    serve.add_argument("--port", type=int, default=8765, help="port (default: 8765)")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command in {None, "launch"}:
        from genesis_core.app import interactive, run_launcher
        if args.command is None and not interactive():
            parser.print_help()
            return 0
        return run_launcher(
            mode="terminal" if getattr(args, "terminal", False) else "web" if getattr(args, "web", False) else None,
            ask=getattr(args, "ask", False),
        )
    if args.command == "link":
        from genesis_core import link as genesis_link
        from genesis_core.native_runtime import NativeRuntimeError
        try:
            if args.link_action == "host":
                genesis_link.host(args.model, args.port)
            elif args.link_action == "join":
                name = genesis_link.join(args.url, args.key)
                print(f"Linked. GENESIS now uses {name} on your computer. `genesis link off` to undo.")
            else:
                print("Link removed." if genesis_link.leave() else "No link is set.")
        except (genesis_link.LinkError, NativeRuntimeError) as exc:
            print(f"Link error: {exc}", file=sys.stderr)
            return 2
        return 0
    if args.command == "explore":
        from genesis_core.explorer_cli import run_explore
        return run_explore(args)
    if args.command == "provision":
        from genesis_core import provisioning
        steps = provisioning.provision_all(
            report=lambda m: print(m), searxng=not args.no_searxng, check_only=args.check)
        print("GENESIS CORE — TOOLS\n" + provisioning.format_steps(steps))
        return 1 if any(step.status == "failed" for step in steps) else 0
    if args.command == "tui":
        run_first_start_if_needed()
        from genesis_core import provisioning
        for step in provisioning.startup_tasks(report=lambda m: print(m), interactive=sys.stdin.isatty()):
            print(f"  {step.name}: {step.status} {step.detail}".rstrip())
        from genesis_core.tui import run_tui
        return run_tui()
    if args.command == "doctor":
        _print_hardware()
        return 0
    if args.command == "welcome":
        print_welcome()
        return 0
    if args.command == "test":
        from genesis_core.diagnostics import format_report, run_test_bench
        report = run_test_bench(DEFAULT_HOME, include_models=args.full)
        print(format_report(report))
        if args.json_report:
            target = Path(args.json_report).expanduser()
            try:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n",
                                  encoding="utf-8")
                print(f"JSON report: {target}")
            except OSError as exc:
                print(f"Could not write JSON report: {exc}", file=sys.stderr)
                return 2
        return 1 if report["overall"] == "fail" else 0
    if args.command == "init":
        return _init()
    if args.command == "setup":
        return run_setup()
    if args.command == "recommend":
        hardware = inspect_hardware()
        total, available = hardware["memory_total_bytes"], hardware["memory_available_bytes"]
        profile = resource_profile(hardware)
        print(f"GENESIS — RECOMMANDATIONS ({profile['label']})")
        print(f"RAM totale : {format_bytes(total)} | disponible : {format_bytes(available)}")
        for index, item in enumerate(recommend_models(total, available), 1):
            print(f"  {index}. {item['name']} — {item['label']} (~{item['download_gb']:.2f} Go)")
            print(f"     RAM d'exécution estimée : ~{item['estimated_runtime_gb']:.1f} Go")
            print(f"     {item['description']}")
            if item["warning"]:
                print(f"     ATTENTION : {item['warning']}")
        print("L'estimation dépend de la quantification, du contexte et des autres applications.")
        print("Lancer genesis setup pour choisir un modèle via Ollama.")
        return 0
    if args.command == "model":
        if args.model_action == "set":
            try:
                path = set_model(args.provider, args.name, args.url)
            except ValueError as exc:
                print(f"Configuration error: {exc}", file=sys.stderr)
                return 2
            print(f"Primary model saved to {path}: {args.provider}/{args.name}")
            return 0
        selected = read_settings().get("model")
        if selected:
            print(f"Primary model: {selected.get('provider')}/{selected.get('name')}")
            print(f"Base URL: {selected.get('base_url', 'provider default')}")
        else:
            print("No primary model selected. GENESIS will auto-detect a local model.")
        return 0
    if args.command == "search":
        try:
            if args.search_action == "set":
                path = set_search_settings(args.provider, args.url)
                print(f"Search provider saved to {path}: {args.provider}")
                if args.provider == "searxng":
                    print(f"SearXNG endpoint: {args.url.rstrip('/')}")
                return 0
            settings = get_search_settings()
            print(f"Search provider: {settings['provider']}")
            print(f"SearXNG URL: {settings['searxng_url'] or '(not configured)'}")
            return 0
        except ValueError as exc:
            print(f"Search configuration error: {exc}", file=sys.stderr)
            return 2
    if args.command == "models":
        print("GENESIS CORE — LOCAL MODEL RUNTIMES")
        for runtime in discover_runtimes():
            print(f"\n{runtime.provider}: {'ONLINE' if runtime.available else 'OFFLINE'} — {runtime.base_url}")
            print(f"  {runtime.detail}")
            for item in runtime.models:
                print(f"  • {item}")
        return 0
    if args.command in {"studio", "serve"}:
        run_first_start_if_needed()
        from genesis_core import provisioning
        if provisioning.auto_enabled() and not provisioning.extra_available("web"):
            provisioning.ensure_extra("web", report=lambda m: print(m))
        try:
            import uvicorn
        except ImportError:
            print('Web dependencies missing. Install with: pip install -e ".[web]"', file=sys.stderr)
            return 2
        from genesis_core.web import app
        print(f"GENESIS Studio: http://{args.host}:{args.port}")
        uvicorn.run(app, host=args.host, port=args.port, log_level="info")
        return 0
    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
