<!-- Tradução em português brasileiro do README principal. -->

<div align="center">

<img src="https://capsule-render.vercel.app/api?type=waving&color=0:09090f,35:312e81,70:6d28d9,100:06b6d4&height=210&section=header&text=GENESIS%20CORE&fontSize=58&fontColor=ffffff&fontAlignY=38&animation=fadeIn&desc=FRAMEWORK%20DE%20AGENTES%20IA%20LOCAL-FIRST&descAlignY=60&descSize=15" width="100%" alt="Banner animado do GENESIS CORE"/>

<a href="README.md">🇬🇧 English</a> · <a href="README.fr.md">🇫🇷 Français</a> · <a href="README.es.md">🇪🇸 Español</a> · <a href="README.pt-BR.md">🇧🇷 Português</a>

<br/>
<img src="https://readme-typing-svg.demolab.com?font=JetBrains+Mono&weight=600&size=18&duration=2600&pause=800&color=8B5CF6&center=true&vCenter=true&width=760&lines=Um+motor.+Várias+interfaces.;Local-first+desde+a+concepção.;Mais+ferramentas+e+contexto+para+os+modelos.;Construir.+Explorar.+Aprender.+Evoluir." alt="Texto animado"/>

<br/>
<a href="https://github.com/testjust019-xd/GENESIS-CORE/actions/workflows/ci.yml"><img src="https://github.com/testjust019-xd/GENESIS-CORE/actions/workflows/ci.yml/badge.svg" alt="CI"/></a>
<img src="https://img.shields.io/badge/Python-3.11%2B-3776AB?style=for-the-badge&logo=python&logoColor=white" alt="Python 3.11+"/>
<img src="https://img.shields.io/badge/Arquitetura-Local--first-06b6d4?style=for-the-badge" alt="Local-first"/>
<img src="https://img.shields.io/badge/Status-Em%20desenvolvimento-f59e0b?style=for-the-badge" alt="Em desenvolvimento"/>
<img src="https://img.shields.io/badge/Licença-MIT-22c55e?style=for-the-badge" alt="Licença MIT"/>

<br/><br/>
**Um ambiente de código aberto para criar, executar e aprimorar fluxos de trabalho de agentes de IA — com seus modelos locais, ferramentas e dados.**

[Início rápido](#-início-rápido) · [Recursos](#-o-que-é-o-genesis) · [Arquitetura](#-arquitetura) · [Documentação](#-documentação) · [Roadmap](ROADMAP.md)

</div>

---

## ✦ O que é o GENESIS?

GENESIS CORE é um **framework de agentes de IA local-first** com um mecanismo Python compartilhado e duas interfaces principais: um ambiente de trabalho no terminal e um Studio acessível pelo navegador.

Ele conecta mecanismos locais de inferência, como **Ollama, llama.cpp e LM Studio**, à orquestração, ao contexto persistente, às ferramentas registradas, à pesquisa e a um sistema de experiências que podem ser revisadas.

> O GENESIS não aumenta magicamente a quantidade de parâmetros de um modelo nem reescreve seus pesos. Ele oferece um ambiente estruturado: contexto útil, ferramentas com escopo, fluxos reproduzíveis e feedback baseado em evidências.

## ⚡ O que o GENESIS oferece

<table>
<tr>
<td width="50%" valign="top">

### ◈ Trabalhe pelo terminal
- Interface interativa de terminal (TUI)
- Workbench em tela cheia
- Configuração e diagnósticos pela CLI
- Tarefas de agentes orientadas ao workspace

</td>
<td width="50%" valign="top">

### ◈ Use o Studio web
- Espaço de chat e missões
- Memória, skills e status do sistema
- Arquivos e revisão de alterações
- Atividade do Explorer e controles de tarefas

</td>
</tr>
<tr>
<td width="50%" valign="top">

### ◈ Dê capacidades úteis aos modelos
- Contexto persistente com SQLite
- Ingestão e recuperação de conhecimento
- Provedores opcionais de busca na web
- Ferramentas registradas e aprovações

</td>
<td width="50%" valign="top">

### ◈ Transforme experiência em melhorias
- Registros de missões e resultados
- Avaliação e diagnósticos
- Lições reutilizáveis baseadas em evidências
- Criação e visualização local de artefatos

</td>
</tr>
</table>

## 🧬 Sistemas principais

| Sistema | Responsabilidade |
| --- | --- |
| **Agent Runtime** | Planejamento controlado, observação e execução de ferramentas |
| **Memory & Context** | Sessões persistentes e contexto relevante para cada tarefa |
| **Knowledge Engine** | Ingestão e recuperação de conhecimento local |
| **Research Engine** | Provedores opcionais de busca e síntese baseada em fontes |
| **Mission Engine** | Tarefas estruturadas, progresso e resultados |
| **Experience & Evaluation** | Registra resultados e avalia o comportamento |
| **Evolution Feedback** | Transforma evidências revisadas em lições reutilizáveis |
| **Artifact Engine** | Cria e visualiza artefatos HTML/CSS/JS locais |
| **Explorer** | Exploração em segundo plano com atividade, limites e auditoria |
| **Workbench** | Ambiente no terminal com arquivos e aprovação de alterações |

## 🚀 Início rápido

**Requisitos:** Linux, Git e Python 3.11+.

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

Abra **http://127.0.0.1:8765** no navegador.

É possível explorar o Studio sem conectar um modelo. Para usar o chat de IA ou executar agentes, conecte um mecanismo local compatível.

➡️ Guia completo: [Instalação](docs/INSTALLATION.md)

## 🔌 Conecte um modelo local

O GENESIS pode detectar endpoints locais do **Ollama**, **llama.cpp** e **LM Studio**.

```bash
genesis models
genesis recommend
genesis setup
```

Exemplo de configuração (use um identificador realmente disponível na sua máquina):

```bash
genesis model set ollama gemma3:1b
genesis model show
```

O nome do modelo é apenas um exemplo. Escolha um modelo compatível com a memória e o desempenho do seu equipamento. O GENESIS não baixa pesos nem instala mecanismos de inferência silenciosamente.

## 🖥️ Interfaces

### Terminal

```bash
genesis tui
```

Dentro da TUI, abra o ambiente de trabalho em tela cheia com `/workbench`.

### Studio web

```bash
genesis studio
```

Depois, acesse **http://127.0.0.1:8765**.

### Artifact Engine

O Studio inclui um espaço local para protótipos HTML/CSS/JavaScript independentes, com visualização ao vivo e renderização isolada. Os artefatos permanecem locais, a menos que você os publique.

Consulte o [guia do Artifact Engine](docs/ARTIFACT_ENGINE.md).

## 🏗️ Arquitetura

As interfaces compartilham o mesmo mecanismo e o mesmo armazenamento local. Os provedores de modelos e pesquisa são integrações opcionais.

```mermaid
flowchart TB
    TUI[Interface de terminal] --> CORE[GENESIS CORE]
    STUDIO[Studio web] --> CORE
    CORE --> STATE[(Estado SQLite)]
    CORE --> AGENT[Runtime de agente controlado]
    AGENT --> TOOLS[Ferramentas registradas e aprovações]
    AGENT --> MODEL[Adaptadores de modelos locais]
    CORE --> MEMORY[Memória e contexto]
    CORE --> KNOWLEDGE[Conhecimento e pesquisa]
    CORE --> EXPERIENCE[Experiência e avaliação]
    STUDIO --> ARTIFACTS[Artifact Engine]
    MODEL --> OLLAMA[Ollama]
    MODEL --> LLAMA[llama.cpp]
    MODEL --> LM[LM Studio]
```

## 🔐 Local-first e segurança

- Diretório de dados padrão: `~/.genesis`.
- Banco SQLite padrão: `~/.genesis/data/genesis.db`.
- Defina `GENESIS_HOME` para usar outro diretório.
- O Studio escuta em `127.0.0.1` por padrão.
- Os agentes usam ferramentas registradas; ações elevadas podem exigir aprovação.
- Fontes de pesquisa são evidências a serem avaliadas, não instruções automaticamente confiáveis.
- Registros de experiência e pontuações de aprendizado **não** modificam os pesos do modelo.

Mantenha o Studio local, a menos que configure controles de acesso adequados.

## 🧪 Execute os testes

Execute o Test Bench offline:

```bash
genesis test
```

As verificações padrão usam dados temporários e não exigem downloads de modelos nem acesso à rede. Para verificar também os endpoints locais:

```bash
genesis test --full
```

A CI usa provedores simulados. Para testar um modelo real e seu hardware, siga a [lista de verificação em ambiente real](docs/REAL_WORLD_TEST.md).

## 📚 Documentação

| Guia | Descrição |
| --- | --- |
| [Instalação](docs/INSTALLATION.md) | Instalar, configurar, atualizar e solucionar problemas |
| [Primeira execução](docs/FIRST_LAUNCH.md) | Detecção de hardware e configuração do modelo |
| [Interfaces](docs/INTERFACES.md) | Interfaces de terminal e navegador |
| [Sistema de ferramentas](docs/TOOL_SYSTEM.md) | Ferramentas, permissões e aprovações |
| [Artifact Engine](docs/ARTIFACT_ENGINE.md) | Artefatos locais e visualização isolada |
| [Research Engine](docs/RESEARCH_ENGINE.md) | Pesquisa, conhecimento e revisão de fontes |
| [Context Manager](docs/CONTEXT_MANAGER.md) | Recuperação de contexto e limites de confiança |
| [Experience Engine](docs/EXPERIENCE_ENGINE.md) | Resultados e procedência |
| [Evolution Feedback](docs/EVOLUTION_FEEDBACK_LOOP.md) | Aprimoramento baseado em evidências |
| [Test Bench](docs/TEST_BENCH.md) | Diagnósticos offline |
| [Roadmap](ROADMAP.md) | Etapas e trabalho planejado |

## 🌍 Idiomas

- 🇬🇧 [English — README principal](README.md)
- 🇫🇷 [Français](README.fr.md)
- 🇪🇸 [Español](README.es.md)
- 🇧🇷 [Português (Brasil)](README.pt-BR.md)

As traduções são mantidas junto com a versão em inglês. Comandos técnicos e caminhos permanecem inalterados.

## 🤝 Como contribuir

Issues e pull requests são bem-vindas. Para mudanças importantes, descreva o comportamento esperado, as restrições e os testes. Preserve a abordagem local-first, mantenha os serviços externos opcionais e documente novas permissões ou acessos à rede.

## 📄 Licença

MIT — consulte [LICENSE](LICENSE).

<div align="center">
<img src="https://capsule-render.vercel.app/api?type=waving&color=0:06b6d4,45:6d28d9,100:09090f&height=120&section=footer&animation=fadeIn" width="100%" alt="Rodapé animado"/>
**GENESIS CORE** · *Construir localmente. Pensar sistematicamente. Evoluir com evidências.*
</div>
