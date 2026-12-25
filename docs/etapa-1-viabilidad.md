# Etapa 1: viabilidad de la ingesta

Investigación del 25/12/2026. **Estado: falta la validación con un directo real.**

## Plataforma

Davoo transmite en Kick (`davooxeneize`). No se encontró actividad reciente en Twitch, así que
el prototipo usa solo Kick.

| | Kick | Twitch |
|---|---|---|
| Autenticación | App Access Token (client credentials) | No verificado en esta investigación |
| Id de usuario | `GET /public/v1/channels?slug=` | No verificado |
| Estado del directo | `GET /public/v1/users/livestreams?user_id=` (hasta 100 ids) | Get Streams; no verificado |
| Notificaciones | Webhook `livestream.status.updated` | No verificado |
| Miniatura | Campo `thumbnail` | URL con ancho y alto; se actualiza cada ~5 min |
| Límites de solicitudes | No encontrados en la documentación | No verificado |
| Caché de contenido | Hasta 24 h, sin compartir | Hasta 24 h, sin compartir |

Los datos de Twitch deben verificarse en su documentación antes de sumar esa plataforma.

## Decisiones

- **Polling en lugar de webhooks:** los webhooks necesitan una URL pública y el monitor corre en una PC.
- **SQLite:** hay un solo equipo y poco volumen.
- **Modelo local `qwen3-vl:2b-instruct`:** entra en una PC con 6 GB de RAM y sin GPU dedicada.
  Se espera que sea lento y poco confiable para marcas y modelos exactos.
- **Captura y análisis separados:** un análisis lento no hace perder capturas.

## Límites legales

No es asesoramiento legal.

- Los [términos de desarrollador de Kick](https://dev.kick.com/terms-of-service) permiten cachear
  contenido hasta 24 h sin compartirlo con terceros y prohíben redistribuir los datos de la API.
- Los [términos generales](https://kick.com/terms-of-service) prohíben el scraping y el acceso por
  medios no autorizados. No se captura el video ni se evitan bloqueos.
- **Pendiente antes de publicar la web:** confirmar con Kick qué datos derivados se pueden mostrar, y
  revisar derechos de imagen y marcas. No publicar fotos del streamer sin permiso.

## Modelo de datos

Existen países, streamers, canales, directos, capturas y análisis. En las etapas 3 y 4 se agregan
marcas, modelos, prendas, registros de uso y precios. Una prenda existe una sola vez; cada directo
en que aparece suma un **registro de uso**. Un análisis es una estimación: no crea una prenda por sí solo.

## Validación pendiente

Completar tras monitorear un directo (`report --detail`) y revisar unas 20 capturas antes de que se borren.

| Medición | Resultado |
|---|---|
| Demora en detectar el directo (objetivo: 3 min o menos) | |
| Resolución de la miniatura | |
| Intervalo entre imágenes distintas | |
| Capturas donde se ve la prenda superior (objetivo: 50 % o más) | |
| Aciertos de tipo y color principal (objetivo: ~70 %) | |
| Aciertos de marca | |
| Tiempo de análisis por imagen | |

Si falla la imagen, se replantea la fuente. Si falla el modelo, se evalúa otro o mejor hardware.

## Fuentes

- [API de directos](https://docs.kick.com/apis/livestreams), [canales](https://docs.kick.com/apis/channels)
  y [eventos](https://docs.kick.com/events/event-types) de Kick
- [Miniaturas de Twitch](https://help.twitch.tv/s/article/how-do-thumbnails-work?language=en_US) y
  [acuerdo de desarrollador](https://legal.twitch.com/legal/developer-agreement)
- [Comportamiento observado de las miniaturas de Kick](https://github.com/Rapahannock/Kick-Stream-Monitor/pull/14)
  (proyecto de terceros)
