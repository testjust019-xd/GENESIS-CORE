<!-- Traducción al español del README principal. -->

<div align="center">

<img src="https://capsule-render.vercel.app/api?type=waving&color=0:09090f,35:312e81,70:6d28d9,100:06b6d4&height=210&section=header&text=GENESIS%20CORE&fontSize=58&fontColor=ffffff&fontAlignY=38&animation=fadeIn&desc=FRAMEWORK%20DE%20AGENTES%20IA%20LOCAL-FIRST&descAlignY=60&descSize=15" width="100%" alt="Banner animado de GENESIS CORE"/>

<a href="README.md">🇬🇧 English</a> · <a href="README.fr.md">🇫🇷 Français</a> · <a href="README.es.md">🇪🇸 Español</a> · <a href="README.pt-BR.md">🇧🇷 Português</a>

<br/>
<img src="https://readme-typing-svg.demolab.com?font=JetBrains+Mono&weight=600&size=18&duration=2600&pause=800&color=8B5CF6&center=true&vCenter=true&width=760&lines=Un+motor.+Varias+interfaces.;Local-first+desde+el+diseño.;Mejores+herramientas+y+contexto+para+los+modelos.;Construir.+Explorar.+Aprender.+Evolucionar." alt="Texto animado"/>

<br/>
<a href="https://github.com/testjust019-xd/GENESIS-CORE/actions/workflows/ci.yml"><img src="https://github.com/testjust019-xd/GENESIS-CORE/actions/workflows/ci.yml/badge.svg" alt="CI"/></a>
<img src="https://img.shields.io/badge/Python-3.11%2B-3776AB?style=for-the-badge&logo=python&logoColor=white" alt="Python 3.11+"/>
<img src="https://img.shields.io/badge/Arquitectura-Local--first-06b6d4?style=for-the-badge" alt="Local-first"/>
<img src="https://img.shields.io/badge/Estado-Desarrollo-f59e0b?style=for-the-badge" alt="En desarrollo"/>
<img src="https://img.shields.io/badge/Licencia-MIT-22c55e?style=for-the-badge" alt="Licencia MIT"/>

<br/><br/>
**Un entorno de código abierto para crear, ejecutar y mejorar flujos de trabajo de agentes IA, con tus modelos locales, herramientas y datos.**

[Inicio rápido](#-inicio-rápido) · [Funciones](#-qué-es-genesis) · [Arquitectura](#-arquitectura) · [Documentación](#-documentación) · [Roadmap](ROADMAP.md)

</div>

---

## ✦ ¿Qué es GENESIS?

GENESIS CORE es un **framework de agentes IA local-first** con un motor Python compartido y dos interfaces principales: un espacio de trabajo en la terminal y un Studio accesible desde el navegador.

Conecta motores de inferencia locales como **Ollama, llama.cpp y LM Studio** con orquestación, contexto persistente, herramientas registradas, investigación y un sistema de experiencias revisables.

> GENESIS no aumenta mágicamente el número de parámetros de un modelo ni reescribe sus pesos. Le proporciona un entorno estructurado: contexto útil, herramientas con límites, flujos reproducibles y retroalimentación basada en evidencias.

## ⚡ Qué ofrece GENESIS

<table>
<tr>
<td width="50%" valign="top">

### ◈ Trabaja desde la terminal
- Interfaz interactiva de terminal (TUI)
- Workbench a pantalla completa
- Configuración y diagnósticos por CLI
- Tareas de agentes orientadas al workspace

</td>
<td width="50%" valign="top">

### ◈ Usa el Studio web
- Espacio de chat y misiones
- Memoria, skills y estado del sistema
- Archivos y revisión de cambios
- Actividad Explorer y controles de tareas

</td>
</tr>
<tr>
<td width="50%" valign="top">

### ◈ Añade capacidades útiles a los modelos
- Contexto persistente con SQLite
- Ingesta y recuperación de conocimiento
- Proveedores opcionales de búsqueda web
- Herramientas registradas y aprobaciones

</td>
<td width="50%" valign="top">

### ◈ Convierte la experiencia en mejoras
- Registros de misiones y resultados
- Evaluación y diagnósticos
- Lecciones reutilizables basadas en evidencias
- Creación y vista previa local de artefactos

</td>
</tr>
</table>

## 🧬 Sistemas principales

| Sistema | Responsabilidad |
| --- | --- |
| **Agent Runtime** | Planificación limitada, observación y ejecución de herramientas |
| **Memory & Context** | Sesiones persistentes y contexto relevante para cada tarea |
| **Knowledge Engine** | Ingesta y recuperación de conocimiento local |
| **Research Engine** | Búsqueda opcional y síntesis basada en fuentes |
| **Mission Engine** | Tareas estructuradas, progreso y resultados |
| **Experience & Evaluation** | Registra resultados y evalúa el comportamiento |
| **Evolution Feedback** | Convierte evidencias revisadas en lecciones reutilizables |
| **Artifact Engine** | Crea y previsualiza artefactos HTML/CSS/JS locales |
| **Explorer** | Exploración en segundo plano con actividad, límites y auditoría |
| **Workbench** | Espacio de terminal con archivos y aprobación de cambios |

## 🚀 Inicio rápido

**Requisitos:** Linux, Git y Python 3.11+.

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

Abre **http://127.0.0.1:8765** en tu navegador.

Puedes explorar Studio sin conectar un modelo. Para usar el chat IA o ejecutar agentes, conecta un motor local compatible.

➡️ Guía completa: [Instalación](docs/INSTALLATION.md)

## 🔌 Conectar un modelo local

GENESIS puede detectar endpoints locales de **Ollama**, **llama.cpp** y **LM Studio**.

```bash
genesis models
genesis recommend
genesis setup
```

Ejemplo de configuración (usa un identificador disponible realmente en tu equipo):

```bash
genesis model set ollama gemma3:1b
genesis model show
```

El nombre del modelo es solo un ejemplo. Elige uno que se ajuste a la memoria y al rendimiento de tu equipo. GENESIS no descarga pesos ni instala motores de forma silenciosa.

## 🖥️ Interfaces

### Terminal

```bash
genesis tui
```

Dentro de la TUI, abre el espacio de trabajo a pantalla completa con `/workbench`.

### Studio web

```bash
genesis studio
```

Después visita **http://127.0.0.1:8765**.

### Artifact Engine

Studio incluye un espacio local para prototipos HTML/CSS/JavaScript independientes, con vista previa en vivo y renderizado aislado. Los artefactos permanecen locales salvo que tú los publiques.

Consulta la [guía de Artifact Engine](docs/ARTIFACT_ENGINE.md).

## 🏗️ Arquitectura

Las interfaces comparten el mismo motor y almacenamiento local. Los proveedores de modelos y búsqueda son integraciones opcionales.

```mermaid
flowchart TB
    TUI[Interfaz de terminal] --> CORE[GENESIS CORE]
    STUDIO[Studio web] --> CORE
    CORE --> STATE[(Estado SQLite)]
    CORE --> AGENT[Runtime de agente limitado]
    AGENT --> TOOLS[Herramientas registradas y aprobaciones]
    AGENT --> MODEL[Adaptadores de modelos locales]
    CORE --> MEMORY[Memoria y contexto]
    CORE --> KNOWLEDGE[Conocimiento e investigación]
    CORE --> EXPERIENCE[Experiencia y evaluación]
    STUDIO --> ARTIFACTS[Artifact Engine]
    MODEL --> OLLAMA[Ollama]
    MODEL --> LLAMA[llama.cpp]
    MODEL --> LM[LM Studio]
```

## 🔐 Local-first y seguridad

- Directorio de datos predeterminado: `~/.genesis`.
- Base SQLite predeterminada: `~/.genesis/data/genesis.db`.
- Define `GENESIS_HOME` para usar otro directorio.
- Studio escucha en `127.0.0.1` de forma predeterminada.
- Los agentes utilizan herramientas registradas; las acciones elevadas pueden requerir aprobación.
- Las fuentes de investigación son evidencias que deben revisarse, no instrucciones confiables automáticamente.
- Los registros de experiencia y las puntuaciones de aprendizaje **no** modifican los pesos del modelo.

Mantén Studio en local a menos que configures controles de acceso adecuados.

## 🧪 Ejecutar pruebas

Ejecuta el banco de pruebas sin conexión:

```bash
genesis test
```

Las comprobaciones predeterminadas usan datos temporales y no necesitan descargar modelos ni acceder a la red. Para comprobar también endpoints locales:

```bash
genesis test --full
```

CI utiliza proveedores simulados. Para probar un modelo real y tu hardware, sigue la [lista de verificación del mundo real](docs/REAL_WORLD_TEST.md).

## 📚 Documentación

| Guía | Descripción |
| --- | --- |
| [Instalación](docs/INSTALLATION.md) | Instalar, configurar, actualizar y solucionar problemas |
| [Primer inicio](docs/FIRST_LAUNCH.md) | Detección de hardware y configuración del modelo |
| [Interfaces](docs/INTERFACES.md) | Interfaces de terminal y navegador |
| [Sistema de herramientas](docs/TOOL_SYSTEM.md) | Herramientas, permisos y aprobaciones |
| [Artifact Engine](docs/ARTIFACT_ENGINE.md) | Artefactos locales y vista previa aislada |
| [Research Engine](docs/RESEARCH_ENGINE.md) | Búsqueda, conocimiento y revisión de fuentes |
| [Context Manager](docs/CONTEXT_MANAGER.md) | Recuperación del contexto y límites de confianza |
| [Experience Engine](docs/EXPERIENCE_ENGINE.md) | Resultados y procedencia |
| [Evolution Feedback](docs/EVOLUTION_FEEDBACK_LOOP.md) | Mejora basada en evidencias |
| [Test Bench](docs/TEST_BENCH.md) | Diagnósticos sin conexión |
| [Roadmap](ROADMAP.md) | Hitos y trabajo previsto |

## 🌍 Idiomas

- 🇬🇧 [English — README principal](README.md)
- 🇫🇷 [Français](README.fr.md)
- 🇪🇸 [Español](README.es.md)
- 🇧🇷 [Português (Brasil)](README.pt-BR.md)

Las traducciones se mantienen junto a la versión inglesa. Los comandos técnicos y las rutas permanecen sin cambios.

## 🤝 Contribuir

Las issues y pull requests son bienvenidas. Para cambios importantes, describe el comportamiento esperado, las limitaciones y las pruebas. Conserva el enfoque local-first, mantén opcionales los servicios externos y documenta los nuevos permisos o accesos de red.

## 📄 Licencia

MIT — consulta [LICENSE](LICENSE).

<div align="center">
<img src="https://capsule-render.vercel.app/api?type=waving&color=0:06b6d4,45:6d28d9,100:09090f&height=120&section=footer&animation=fadeIn" width="100%" alt="Pie de página animado"/>
**GENESIS CORE** · *Construir localmente. Pensar sistemáticamente. Evolucionar con evidencias.*
</div>
