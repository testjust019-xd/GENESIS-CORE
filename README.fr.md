<!-- Traduction française du README principal. -->

<div align="center">

<img src="https://capsule-render.vercel.app/api?type=waving&color=0:09090f,35:312e81,70:6d28d9,100:06b6d4&height=210&section=header&text=GENESIS%20CORE&fontSize=58&fontColor=ffffff&fontAlignY=38&animation=fadeIn&desc=FRAMEWORK%20D%27AGENTS%20IA%20LOCAL-FIRST&descAlignY=60&descSize=15" width="100%" alt="Bannière animée GENESIS CORE"/>

<a href="README.md">🇬🇧 English</a> · <a href="README.fr.md">🇫🇷 Français</a> · <a href="README.es.md">🇪🇸 Español</a> · <a href="README.pt-BR.md">🇧🇷 Português</a>

<br/>
<img src="https://readme-typing-svg.demolab.com?font=JetBrains+Mono&weight=600&size=18&duration=2600&pause=800&color=8B5CF6&center=true&vCenter=true&width=760&lines=Un+moteur.+Plusieurs+interfaces.;Local-first+par+conception.;De meilleurs+outils+et+contextes+pour+les+modèles.;Construire.+Explorer.+Apprendre.+Évoluer." alt="Texte animé"/>

<br/>
<a href="https://github.com/testjust019-xd/GENESIS-CORE/actions/workflows/ci.yml"><img src="https://github.com/testjust019-xd/GENESIS-CORE/actions/workflows/ci.yml/badge.svg" alt="CI"/></a>
<img src="https://img.shields.io/badge/Python-3.11%2B-3776AB?style=for-the-badge&logo=python&logoColor=white" alt="Python 3.11+"/>
<img src="https://img.shields.io/badge/Architecture-Local--first-06b6d4?style=for-the-badge" alt="Local-first"/>
<img src="https://img.shields.io/badge/Statut-Développement-f59e0b?style=for-the-badge" alt="En développement"/>
<img src="https://img.shields.io/badge/Licence-MIT-22c55e?style=for-the-badge" alt="Licence MIT"/>

<br/><br/>
**Un environnement open source pour construire, exécuter et améliorer des workflows d'agents IA — avec vos modèles locaux, vos outils et vos données.**

[Démarrage rapide](#-démarrage-rapide) · [Fonctionnalités](#-que-propose-genesis-) · [Architecture](#-architecture) · [Documentation](#-documentation) · [Roadmap](ROADMAP.md)

</div>

---

## ✦ Qu'est-ce que GENESIS ?

GENESIS CORE est un **framework d'agents IA local-first** construit autour d'un moteur Python partagé et de deux interfaces principales : un espace de travail dans le terminal et un Studio accessible depuis le navigateur.

Il connecte des moteurs d'inférence locaux comme **Ollama, llama.cpp et LM Studio** à l'orchestration, au contexte persistant, aux outils enregistrés, à la recherche et à un système d'apprentissage fondé sur des expériences vérifiables.

> GENESIS n'augmente pas magiquement le nombre de paramètres d'un modèle et ne modifie pas ses poids. Il lui fournit un environnement structuré : contexte utile, outils limités, workflows reproductibles et retours fondés sur des preuves.

## ⚡ Que propose GENESIS ?

<table>
<tr>
<td width="50%" valign="top">

### ◈ Travailler dans le terminal
- Interface terminal interactive (TUI)
- Workbench plein écran
- Configuration et diagnostics en CLI
- Tâches d'agents orientées workspace

</td>
<td width="50%" valign="top">

### ◈ Utiliser le Studio web
- Espace de chat et de missions
- Mémoire, skills et état du système
- Fichiers et validation des modifications
- Activité Explorer et contrôle des tâches

</td>
</tr>
<tr>
<td width="50%" valign="top">

### ◈ Donner des capacités utiles aux modèles
- Contexte persistant avec SQLite
- Ingestion et recherche de connaissances
- Fournisseurs de recherche web optionnels
- Outils enregistrés et validations

</td>
<td width="50%" valign="top">

### ◈ Transformer l'expérience en améliorations
- Historique des missions et résultats
- Évaluation et diagnostics
- Leçons réutilisables fondées sur des preuves
- Création et aperçu local d'artefacts

</td>
</tr>
</table>

## 🧬 Les systèmes principaux

| Système | Rôle |
| --- | --- |
| **Agent Runtime** | Planification encadrée, observation et exécution d'outils |
| **Memory & Context** | Sessions persistantes et contexte adapté aux tâches |
| **Knowledge Engine** | Ingestion et recherche dans les connaissances locales |
| **Research Engine** | Fournisseurs de recherche optionnels et synthèse des sources |
| **Mission Engine** | Tâches structurées, progression et résultats |
| **Experience & Evaluation** | Enregistre les résultats et évalue le comportement |
| **Evolution Feedback** | Transforme les preuves examinées en leçons réutilisables |
| **Artifact Engine** | Crée et prévisualise des artefacts HTML/CSS/JS locaux |
| **Explorer** | Exploration en arrière-plan avec activité, limites et audit |
| **Workbench** | Espace terminal avec fichiers et validation des changements |

## 🚀 Démarrage rapide

**Prérequis :** Linux, Git et Python 3.11+.

```bash
git clone https://github.com/testjust019-xd/GENESIS-CORE.git
cd GENESIS-CORE

python3 -m venv .venv
source .venv/bin/activate

python -m pip install --upgrade pip
python -m pip install -e ".[web,dev]"

genesis test
genesis init
genesis studio
```

Ouvre **http://127.0.0.1:8765** dans ton navigateur.

Tu peux découvrir le Studio sans connecter de modèle. Pour utiliser le chat IA ou l'exécution d'agents, connecte un moteur local compatible.

➡️ Guide complet : [Installation](docs/INSTALLATION.md)

## 🔌 Connecter un modèle local

GENESIS peut détecter les endpoints locaux de **Ollama**, **llama.cpp** et **LM Studio**.

```bash
genesis models
genesis recommend
genesis setup
```

Exemple de configuration (utilise un identifiant réellement disponible sur ta machine) :

```bash
genesis model set ollama gemma3:1b
genesis model show
```

Le nom du modèle est un exemple. Choisis un modèle adapté à la mémoire et aux performances de ta machine. GENESIS ne télécharge pas silencieusement de poids et n'installe pas de moteur d'inférence à ton insu.

## 🖥️ Les interfaces

### Terminal

```bash
genesis tui
```

Dans la TUI, ouvre l'espace de travail plein écran avec `/workbench`.

### Studio web

```bash
genesis studio
```

Puis visite **http://127.0.0.1:8765**.

### Artifact Engine

Le Studio comprend un espace d'artefacts local pour les prototypes HTML/CSS/JavaScript autonomes, avec aperçu en direct et rendu isolé. Les artefacts restent locaux tant que tu ne les publies pas toi-même.

Voir le [guide Artifact Engine](docs/ARTIFACT_ENGINE.md).

## 🏗️ Architecture

Les interfaces utilisent le même moteur et le même stockage local. Les fournisseurs de modèles et de recherche sont des intégrations optionnelles.

```mermaid
flowchart TB
    TUI[Interface terminal] --> CORE[GENESIS CORE]
    STUDIO[Studio web] --> CORE
    CORE --> STATE[(État SQLite)]
    CORE --> AGENT[Runtime agent encadré]
    AGENT --> TOOLS[Outils enregistrés et validations]
    AGENT --> MODEL[Adaptateurs de modèles locaux]
    CORE --> MEMORY[Mémoire et contexte]
    CORE --> KNOWLEDGE[Connaissances et recherche]
    CORE --> EXPERIENCE[Expérience et évaluation]
    STUDIO --> ARTIFACTS[Artifact Engine]
    MODEL --> OLLAMA[Ollama]
    MODEL --> LLAMA[llama.cpp]
    MODEL --> LM[LM Studio]
```

## 🔐 Local-first et sécurité

- Dossier de données par défaut : `~/.genesis`.
- Base SQLite par défaut : `~/.genesis/data/genesis.db`.
- Définis `GENESIS_HOME` pour utiliser un autre dossier.
- Le Studio écoute sur `127.0.0.1` par défaut.
- Les agents utilisent des outils enregistrés ; les actions sensibles peuvent demander une validation.
- Les sources de recherche sont des éléments à examiner, pas des instructions automatiquement fiables.
- Les scores d'expérience et d'apprentissage ne modifient **pas** les poids du modèle.

Garde le Studio en local tant que tu n'as pas configuré de contrôles d'accès adaptés.

## 🧪 Lancer les tests

Lance le banc de tests hors ligne :

```bash
genesis test
```

Les vérifications par défaut utilisent des données temporaires et ne nécessitent ni téléchargement de modèle ni accès réseau. Pour vérifier aussi les endpoints locaux :

```bash
genesis test --full
```

La CI utilise des fournisseurs simulés. Pour tester un vrai modèle et ton matériel, suis la [checklist de vérification réelle](docs/REAL_WORLD_TEST.md).

## 📚 Documentation

| Guide | Description |
| --- | --- |
| [Installation](docs/INSTALLATION.md) | Installer, configurer, mettre à jour et dépanner |
| [Premier lancement](docs/FIRST_LAUNCH.md) | Détection matérielle et configuration du modèle |
| [Interfaces](docs/INTERFACES.md) | Interfaces terminal et navigateur |
| [Système d'outils](docs/TOOL_SYSTEM.md) | Outils, permissions et validations |
| [Artifact Engine](docs/ARTIFACT_ENGINE.md) | Artefacts locaux et aperçu isolé |
| [Research Engine](docs/RESEARCH_ENGINE.md) | Recherche, connaissances et examen des sources |
| [Context Manager](docs/CONTEXT_MANAGER.md) | Récupération du contexte et limites de confiance |
| [Experience Engine](docs/EXPERIENCE_ENGINE.md) | Résultats et provenance |
| [Evolution Feedback](docs/EVOLUTION_FEEDBACK_LOOP.md) | Amélioration fondée sur des preuves |
| [Test Bench](docs/TEST_BENCH.md) | Diagnostics hors ligne |
| [Roadmap](ROADMAP.md) | Étapes et travaux prévus |

## 🌍 Langues

- 🇬🇧 [English — README principal](README.md)
- 🇫🇷 [Français](README.fr.md)
- 🇪🇸 [Español](README.es.md)
- 🇧🇷 [Português (Brasil)](README.pt-BR.md)

Les traductions sont maintenues avec la version anglaise. Les commandes et chemins techniques restent inchangés.

## 🤝 Contribuer

Les issues et pull requests sont les bienvenues. Pour les changements importants, décris le comportement attendu, les contraintes et les tests. Préserve l'approche local-first, garde les services optionnels et documente les nouvelles permissions ou connexions réseau.

## 📄 Licence

MIT — voir [LICENSE](LICENSE).

<div align="center">
<img src="https://capsule-render.vercel.app/api?type=waving&color=0:06b6d4,45:6d28d9,100:09090f&height=120&section=footer&animation=fadeIn" width="100%" alt="Pied de page animé"/>
**GENESIS CORE** · *Construire localement. Penser systématiquement. Évoluer avec des preuves.*
</div>
