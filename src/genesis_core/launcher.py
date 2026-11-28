"""First-run launcher and lightweight profile onboarding for GENESIS CORE."""
from __future__ import annotations

import sys
from typing import Any, Callable

from genesis_core.config import read_settings, write_settings

SOURCES = ("GitHub", "Recherche web", "TikTok", "YouTube", "Amis", "Autre")


def collect_profile(*, input_fn: Callable[[str], str] = input,
                    output: Any = None) -> dict[str, Any]:
    """Collect optional local-only profile details once; never sends telemetry."""
    output = output or sys.stdout
    settings = read_settings()
    profile = settings.get("profile")
    if isinstance(profile, dict) and settings.get("first_run_completed"):
        return profile

    print("\n╔══════════════════════════════════════════════╗", file=output)
    print("║          BIENVENUE DANS GENESIS CORE         ║", file=output)
    print("╚══════════════════════════════════════════════╝", file=output)
    print("Ces réponses sont enregistrées uniquement sur cette machine.", file=output)
    name = input_fn("Comment souhaites-tu être appelé ? ").strip()[:64]
    print("\nComment as-tu découvert GENESIS ?", file=output)
    for index, source in enumerate(SOURCES, 1):
        print(f"  {index}. {source}", file=output)
    raw_source = input_fn("Ton choix (Entrée pour ignorer) : ").strip()
    source = ""
    if raw_source:
        try:
            source = SOURCES[int(raw_source) - 1]
        except (ValueError, IndexError):
            source = "Autre"

    print("\nQuel niveau d'autonomie souhaites-tu accorder à GENESIS ?", file=output)
    print("  1. Prudent — confirmation pour les actions sensibles", file=output)
    print("  2. Équilibré — autonomie dans les limites autorisées", file=output)
    print("  3. Étendu — plus d'actions autorisées, sans supprimer les garde-fous", file=output)
    raw_level = input_fn("Niveau (1-3, défaut 1) : ").strip()
    try:
        autonomy = min(3, max(1, int(raw_level))) if raw_level else 1
    except ValueError:
        autonomy = 1

    profile = {"display_name": name, "discovery_source": source}
    settings["profile"] = profile
    settings["autonomy_level"] = autonomy
    settings["first_run_completed"] = True
    write_settings(settings)
    return profile


def choose_interface(*, input_fn: Callable[[str], str] = input,
                     output: Any = None) -> str:
    """Choose the terminal or local web experience without starting services."""
    output = output or sys.stdout
    print("\nOù souhaites-tu ouvrir GENESIS ?", file=output)
    print("  1. Terminal Workbench — interface plein écran", file=output)
    print("  2. Interface Web — navigateur local", file=output)
    print("  3. Configuration — installer/configurer un modèle", file=output)
    print("  0. Quitter", file=output)
    choice = input_fn("Sélection : ").strip().lower()
    return {"1": "tui", "2": "studio", "3": "setup", "0": "quit",
            "t": "tui", "w": "studio", "s": "setup", "q": "quit"}.get(choice, "tui")
