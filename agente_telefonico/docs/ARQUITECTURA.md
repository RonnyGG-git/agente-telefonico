# Agente telefónico — Arquitectura

Estado (2026-11-27): programa propio, separado de Smart Bite, **desplegado 24/7 en Render** (`https://agente-telefonico.onrender.com`).
Registra pedidos, domicilios y reservas desde el simulador web; el código de WhatsApp y llamadas con Twilio existe pero no está conectado.
Tiene dos cerebros: **Claude Haiku 5.5** (si hay `ANTHROPIC_API_KEY`) y el **agente de reglas** como respaldo.

## Canales (fase 5)

| Canal | Webhook en Twilio | Datos |
|---|---|---|
| WhatsApp | `POST /agente/twilio/whatsapp/` | Una sesión por número; se cierra tras `AGENTE_SESION_WHATSAPP_MIN` minutos sin mensajes. `MessageSid` evita procesar dos veces |
| Llamada, al contestar | `POST /agente/twilio/voz/` | `<Gather input="speech">` |
| Llamada, cada turno | `POST /agente/twilio/voz/turno/` | Lo indica el TwiML anterior |
| Llamada, estado | `POST /agente/twilio/voz/estado/` | Cierra la llamada al colgar |

Todos validan `X-Twilio-Signature` con `TWILIO_AUTH_TOKEN` y responden 403 si falta o no coincide.
El número que recibe (`To`) debe existir en **Líneas telefónicas** del admin; ahí se elige la sucursal.

## Reservas y domicilios

- **Reserva:** fases `RESERVA_*`; usa `operativo.services.crear_reserva` y ofrece `horarios_alternativos` si no hay mesa.
- **Domicilio:** fases `DIRECCION` y `REFERENCIA`; `Domicilio.cliente`, `latitud` y `longitud` son opcionales. Por WhatsApp se acepta la ubicación compartida. El agente dicta el código de entrega.

## Decisiones

| Tema | Decisión | Motivo |
|---|---|---|
| Pedido sin mesa | `Orden.mesa` pasa a opcional y se añade `Orden.sucursal` | Un pedido telefónico no tiene mesa; el filtro multi-restaurante pasa a `sucursal__restaurante` |
| Origen | `Orden.ORIGEN_TELEFONO = "AGENTE_TELEFONICO"` | Distinguir el canal en cocina, caja y reportes |
| IA | Claude Haiku 5.5 por la Messages API (`agente_ia.py`) con el intérprete de reglas (`interprete.py`, `rapidfuzz`) como respaldo | Al principio se pidió no usar API key; el 2026-11-27 se agregó Claude para el video, sin perder el modo sin costo |
| Llamada a la API | Loop manual con `client.messages.create`, no el Tool Runner | La llamada queda visible en el código (es lo que muestra el video) y no depende de una función beta |
| Historial de Claude | `Llamada.mensajes_ia` (JSON en la base) | Conversación persistente: sobrevive a reinicios y a varios workers |
| Borrador | Se guarda en `Llamada` (base de datos), no en memoria | Sobrevive a reintentos y a varios workers de gunicorn |
| Idempotencia | `Llamada.identificador` único + `Llamada.orden` OneToOne con `select_for_update` | Un webhook repetido devuelve el mismo pedido |
| Impuestos | No existen en Smart Bite: el total es Σ cantidad × `Producto.precio` | No se inventan reglas comerciales |
| Modalidades | `PARA_LLEVAR` (recoger), `EN_RESTAURANTE` y `DOMICILIO` | Son las que soporta `Orden.tipo_consumo` |
| Pago | Sin cambios: "no pagado" = la orden no tiene `Pago` | Pago y preparación ya están separados |
| Stock | El agente rechaza productos cuya receta no tiene insumos (`AGENTE_VALIDAR_STOCK`) | "Agotado" real, desde inventario |

## Flujo de una llamada

```text
iniciar_llamada(sucursal, identificador)  ── get_or_create (idempotente)
        │
Agente.iniciar()  → saludo + aviso de tratamiento de datos (o "no recibimos pedidos" si la línea está apagada)
        │
Agente.procesar(texto)  (un turno por cada frase reconocida)
        │  interpretar(texto) → Intencion  ──►  Herramientas (consultas y borrador en la BD)
        ▼
 PEDIDO ──"eso es todo"──► DATOS_REGISTRADOS? ─► NOMBRE ─► TELEFONO? ─► MODALIDAD ─► CONFIRMACION
   ▲                                                                                     │
   └──────────── cliente cambia algo / dice "no" (resumen_leido = False) ◄───────────────┤
                                                                                         │ "sí" explícito
                                                              confirmar_pedido(True) ────┘
                                                                     │ transaction.atomic + select_for_update
                                                                     ▼
                                              operativo.services.crear_orden → Orden PENDIENTE (cocina la ve)
                                                                     │
                                              notificar_cocina(orden) → señal pedido_telefonico_registrado
```

Las intenciones globales (pedir un operador, cancelar, consultar el estado, silencio) se atienden en cualquier fase.

## Modo IA (`agente_ia.py`)

`crear_agente(llamada)` devuelve `AgenteIA` si hay `ANTHROPIC_API_KEY` y `Agente` (reglas) si no. Las vistas del simulador y de Twilio usan siempre `crear_agente`.

```text
AgenteIA._responder(texto)
   │  mensajes = Llamada.mensajes_ia + {"role": "user", "content": texto}
   ▼
client.messages.create(model, system=SYSTEM_PROMPT, tools=HERRAMIENTAS, messages, output_config={effort})
   │
   ├─ stop_reason = "tool_use" ─► AgenteIA.ejecutar(nombre, datos) → h_<nombre>() → Herramientas (BD)
   │                               └─ tool_result ─► otra llamada a la API (máx. 6 por turno)
   ├─ stop_reason = "end_turn" ─► el texto es la respuesta al cliente
   └─ error de la API / "refusal" ─► Agente._responder(texto)  (agente de reglas)
   │
   ▼
Llamada.mensajes_ia = historial completo (incluye tool_use y tool_result)
```

- **`SYSTEM_PROMPT`**: identidad (restaurante, sucursal, fecha de hoy, canal), reglas de negocio (precios solo de las herramientas, no cambiar precios, resumen antes de confirmar) y estilo para voz (frases cortas, sin listas ni emojis).
- **13 herramientas** con esquema JSON: `consultar_menu`, `buscar_producto`, `ingredientes`, `agregar_producto`, `cambiar_cantidad`, `ver_pedido`, `guardar_datos_pedido`, `preparar_confirmacion`, `confirmar_pedido`, `preparar_reserva`, `confirmar_reserva`, `estado_pedido`, `terminar_llamada`. Cada una llama a los mismos métodos de `Herramientas` y del `Agente` de reglas.
- **Garantías en el código, no en el prompt:** no hay herramienta que reciba un precio; `confirmar_pedido` y `confirmar_reserva` se rechazan si el resumen no se leyó en un turno anterior del cliente (`datos.resumen_en_turno`); `preparar_*` devuelve en `decir` el resumen exacto que se lee.
- Si Claude confirma o cuelga, el turno termina sin otra llamada a la API (`FinDeTurno`) y el historial se cierra con un `tool_result` para que el siguiente turno sea válido.
- Cada llamada a la API escribe en el log: modelo, `stop_reason`, tokens de entrada y salida, y herramientas usadas.

## Herramientas (`herramientas.py`)

Todas reciben y devuelven datos estructurados, filtran por la sucursal de la llamada y nunca ejecutan SQL libre.

| Herramienta | Entrada | Salida |
|---|---|---|
| `consultar_menu(categoria=None)` | nombre de categoría opcional | lista de productos disponibles |
| `buscar_producto(nombre)` | texto | `ENCONTRADO` / `AMBIGUO` (opciones) / `NO_ENCONTRADO` |
| `consultar_disponibilidad(producto_id, cantidad)` | id, cantidad | `{disponible, motivo: NO_EXISTE·NO_DISPONIBLE·SIN_STOCK}` |
| `consultar_cliente(telefono)` | teléfono (compara los últimos 10 dígitos) | `{id, nombre, telefono}` o `None` |
| `crear_cliente(datos)` | `{nombre, telefono}` | `Cliente` del restaurante |
| `agregar_producto_borrador(id, cantidad)` | | `{ok, cantidad}` o `{ok: False, error}` |
| `modificar_producto_borrador(id, cantidad)` | | igual; `NO_EN_PEDIDO` si no estaba |
| `eliminar_producto_borrador(id)` | | `{ok}` |
| `calcular_total_pedido()` | | líneas, subtotal, impuestos, cargos y total desde la BD |
| `confirmar_pedido(confirmacion_cliente)` | debe ser exactamente `True` | `{ok, pedido_id, duplicado, aviso_cocina}` o error |
| `consultar_estado_pedido(pedido_id)` | id | solo si el pedido es del mismo teléfono |
| `cancelar_borrador_pedido()` | | `{ok}` |

`confirmar_pedido` exige: borrador con productos, resumen leído al cliente después del último cambio,
nombre y modalidad. Los precios se copian de `Producto.precio` dentro de la transacción.

## Archivos

```text
agente_telefonico/
  models.py          LineaTelefonica (número → sucursal, interruptor, número de transferencia),
                     Llamada (estado, fase, borrador, idempotencia), TurnoLlamada (transcripción)
  texto.py           normalización, números en español, enmascarado de tarjetas
  interprete.py      texto → Intencion (reglas + coincidencia difusa de productos)
  herramientas.py    contratos de negocio (tabla anterior)
  conversacion.py    Agente: máquina de estados y redacción de respuestas
  agente_ia.py       AgenteIA: system prompt, herramientas y llamada a la API de Claude
  notificaciones.py  notificar_cocina → señal Django (punto de extensión para la fase 6)
  views.py, urls.py  simulador en el navegador (/agente/simulador/)
  management/commands/purgar_conversaciones.py   política de retención
  migrations/0003_mensajes_ia.py   historial de Claude en Llamada
operativo/services.py  crear_orden(): creación transaccional reutilizable
panel/               panel en vivo, menú, conversaciones y cargar_demo
```

## Variables de entorno

| Variable | Defecto | Uso |
|---|---|---|
| `AGENTE_MAX_SILENCIOS` | 3 | silencios seguidos antes de colgar |
| `AGENTE_MAX_TURNOS` | 60 | límite de turnos por llamada |
| `AGENTE_VALIDAR_STOCK` | true | rechazar productos sin insumos |
| `AGENTE_RETENCION_DIAS` | 30 | días que se guardan las transcripciones |
| `AGENTE_SESION_WHATSAPP_MIN` | 30 | minutos sin mensajes para cerrar una sesión de WhatsApp |
| `AGENTE_VOZ` | Polly.Mia | voz de `<Say>` |
| `AGENTE_IDIOMA_VOZ` | es-MX | idioma de `<Say>` y `<Gather>` |
| `ANTHROPIC_API_KEY` | vacío | con valor responde Claude; vacío, el agente de reglas |
| `AGENTE_IA_MODELO` | claude-haiku-5-5 | modelo de Claude |
| `AGENTE_IA_ESFUERZO` | low | `output_config.effort` (low = respuesta rápida) |
| `AGENTE_IA_TIMEOUT` | 20 | segundos máximos por llamada a la API |
| `TWILIO_AUTH_TOKEN` | vacío | firma de los webhooks; sin él se rechazan |
| `TWILIO_WEBHOOK_BASE` | vacío | URL pública, si difiere de la que recibe Django |

## Simulador (modo demostración)

1. `python manage.py runserver` y entrar como ADMINISTRADOR.
2. Menú lateral → **Agente telefónico** (`/agente/simulador/`).
3. Elegir sucursal y, si quieres, un número "que llama" (para probar clientes registrados).
4. **Llamar**. En Chrome/Edge se usa el micrófono (`SpeechRecognition`, es-CO) y la voz del navegador
   (`speechSynthesis`, prefiere es-CO → es-419 → es-MX). En otros navegadores, escribir en la caja.
5. Ocho segundos sin hablar se envían como silencio. Con «Permitir interrumpir» la voz del agente se corta
   cuando hablas (usa audífonos para que no se escuche a sí mismo).

El reconocimiento de voz de Chrome envía el audio a los servidores de Google: no es "local" en ese sentido.

## Privacidad (Ley 1581 de 2012)

- El saludo informa que es un asistente virtual y que la conversación se guarda solo para gestionar el pedido.
- Las transcripciones enmascaran secuencias tipo tarjeta (13–19 dígitos) antes de guardarse.
- `python manage.py purgar_conversaciones [--dias N]` borra transcripciones antiguas (programarlo a diario).
- El agente no pide ni procesa pagos.
- Pendiente para la fase 5: si se graban llamadas en Twilio, pedir consentimiento explícito y definir dónde se guardan.

## Pruebas

`.\.venv\Scripts\python manage.py test agente_telefonico` — **102 pruebas**, con la telefonía y la API de Claude
simuladas (no hay red ni costo). `tests_ia.py` cubre el modo IA: system prompt y herramientas enviados, precio desde
la base, historial persistente tras un reinicio, confirmación bloqueada en el mismo turno, respaldo ante error o
rechazo de la API, error de una herramienta y colgar. Los 15 escenarios obligatorios:

| # | Escenario | Prueba |
|---|---|---|
| 1 | Pedido correcto | `test_flujo_completo_registra_la_orden_y_la_envia_a_cocina` |
| 2 | Producto inexistente | `test_producto_inexistente_no_se_inventa` |
| 3 | Sin disponibilidad | `test_producto_sin_disponibilidad` |
| 4 | Modificar cantidades | `test_modificar_cantidades` |
| 5 | Eliminar producto | `test_eliminar_producto` |
| 6 | Cancelar antes de confirmar | `test_cancelar_antes_de_confirmar` |
| 7 | Cliente no responde | `test_cliente_no_responde` |
| 8 | Cliente interrumpe | `test_cliente_interrumpe_la_confirmacion` (a nivel de conversación; la voz se corta en el navegador) |
| 9 | Se cae la conexión | `test_se_pierde_la_conexion` |
| 10 | Falla la base de datos | `test_falla_la_base_de_datos`, `test_falla_la_base_al_confirmar_no_anuncia_el_pedido` |
| 11 | Webhook repetido | `test_webhook_repetido_no_duplica` |
| 12 | Falla el aviso a cocina | `test_pedido_registrado_pero_falla_cocina` |
| 13 | Dos llamadas simultáneas | `test_dos_clientes_a_la_vez` (turnos intercalados; no son hilos reales) |
| 14 | Manipular el precio por voz | `test_intento_de_manipular_el_precio` |
| 15 | Estado de un pedido | `test_consultar_estado_de_un_pedido` |

## Limitaciones conocidas

- El agente de reglas entiende bien pedidos, cantidades, precios y confirmaciones, pero frases muy libres pueden
  no entenderse ("No te entendí bien…"). Con Claude activo eso se resuelve; las reglas quedan de respaldo.
- El modo IA solo está probado con la API simulada hasta tener una API key válida (`sk-ant-api03-…`).
- Si la key es inválida, la etiqueta del simulador igual dice «Responde Claude» (solo mira si la variable existe),
  pero cada turno lo responde el agente de reglas.
- Twilio (WhatsApp y llamadas) tiene pruebas con firmas simuladas; se decidió no conectarlo.
- Render Free se duerme tras 15 minutos sin tráfico y la base SQLite se reinicia con la demo: hace falta un ping
  cada 10 minutos.
