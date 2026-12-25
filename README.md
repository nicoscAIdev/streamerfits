# StreamerFits

Catálogo de la ropa que usan los streamers en sus directos. Está en etapa de
**prototipo de ingesta**, con un solo streamer: Davoo Xeneize (Argentina, en Kick).

Detecta el directo con la API oficial de Kick, guarda miniaturas de forma temporal y
estima las prendas con un modelo que corre en tu PC. Todavía no hay catálogo, precios ni web.

## Instalación (Windows, Python 3.12+)

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
Copy-Item .env.example .env
```

1. Creá una app en <https://dev.kick.com> y completá `.env` con sus credenciales.
2. Para el análisis, instalá [Ollama](https://ollama.com/download) y descargá el modelo (~1,9 GB):
   `ollama pull qwen3-vl:2b-instruct`

## Uso

Los comandos se ejecutan desde la raíz del repo, con `.venv\Scripts\python -m streamerfits <comando>`:

| Comando | Qué hace |
|---|---|
| `check` | Muestra si el canal está en vivo y los datos de la miniatura, sin guardar nada |
| `monitor` | Detecta directos y captura miniaturas hasta `Ctrl+C` |
| `analyze [--limit N]` | Analiza las capturas pendientes con el modelo local |
| `report [--detail]` | Resume capturas y análisis; `--detail` lista cada una |
| `purge` | Borra las imágenes vencidas |

La ventana horaria, los intervalos y el modelo se cambian en `config.toml`.
Tests: `.venv\Scripts\python -m pytest`.

## A tener en cuenta

- **La PC tiene que estar encendida y sin suspenderse** para capturar.
- **Las imágenes duran 23 h.** Kick permite cachear hasta 24 h. Con el programa cerrado nada
  las borra: si no vas a volver a usarlo en el día, ejecutá `purge` más tarde o borrá
  `data/captures`. Todos los comandos menos `check` purgan al empezar.
- Las imágenes no se publican ni se envían a servicios externos.
- Las prendas y marcas son **estimaciones sin confirmar**.

Hallazgos, límites legales y criterios para avanzar: [docs/etapa-1-viabilidad.md](docs/etapa-1-viabilidad.md).
