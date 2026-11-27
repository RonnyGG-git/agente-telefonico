# Agente telefónico para restaurantes

Un agente automático que atiende a los clientes de un restaurante **por llamada, por WhatsApp o desde un simulador web**: toma pedidos, los envía a domicilio con un código de entrega, reserva mesas y responde precios, ingredientes y el estado de un pedido. Todo lo que registra aparece en un **panel en vivo**.

No usa ninguna API de inteligencia artificial: entiende al cliente con reglas, listas de palabras y búsqueda aproximada (RapidFuzz), así que no tiene costo por uso ni necesita internet para funcionar en el simulador.

Es el módulo `agente_telefonico` de **Smart Bite**, separado como programa propio con un menú, pedidos, reservas y domicilios simplificados.

## Ejecutar en 4 pasos

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\.venv\Scripts\python manage.py migrate
.\.venv\Scripts\python manage.py cargar_demo
.\.venv\Scripts\python manage.py runserver
```

Abre http://127.0.0.1:8000 y entra con **admin@demo.co / Demo12345**.

`cargar_demo` crea el restaurante **La Brasa Criolla** (sucursal Getsemaní) con 11 platillos, 6 mesas, inventario y recetas. Las Brevas con arequipe no tienen insumos en el inventario, para mostrar cómo el agente responde a un producto agotado.

Para empezar de cero antes de grabar:

```powershell
.\.venv\Scripts\python manage.py flush --noinput
.\.venv\Scripts\python manage.py cargar_demo
```

## Qué tiene

| Pantalla | Qué muestra |
|---|---|
| **Panel en vivo** (`/`) | Conversaciones, pedidos, domicilios y reservas que registra el agente. Se actualiza cada 3 segundos y resalta lo nuevo. Los pedidos se pueden avanzar: confirmar, a cocina, lista, entregada. |
| **Simulador** (`/agente/simulador/`) | Una llamada desde el navegador. Con Chrome o Edge se puede hablar por micrófono y el agente responde en voz alta; también se puede escribir. |
| **Menú** (`/menu/`) | Lo que el agente puede vender y sus precios. |
| **Conversaciones** (`/conversaciones/`) | La transcripción completa de cada llamada o chat. |
| **Admin** (`/admin/`) | Productos, inventario, mesas, líneas telefónicas y todo lo demás. |

## Modo IA con Claude (opcional)

Si existe la variable `ANTHROPIC_API_KEY`, el agente responde con **Claude Haiku 5.5** (`agente_telefonico/agente_ia.py`). Si no existe, o si la API falla o rechaza la petición, responde el agente de reglas, así que nunca se queda mudo.

- Cada turno es una llamada a `client.messages.create(...)` con el **system prompt** (`SYSTEM_PROMPT`), las **herramientas** (`HERRAMIENTAS`: menú, buscar producto, agregar, datos del cliente, confirmar, reservas, estado) y el historial de la conversación.
- Claude no toca la base directamente: pide una herramienta, Django la ejecuta con las mismas funciones del agente de reglas y le devuelve el resultado.
- **Persistente:** el historial con Claude se guarda en `Llamada.mensajes_ia`. Si el servidor se reinicia, la conversación sigue donde iba.
- **Seguro:** no existe ninguna herramienta para poner precios, y `confirmar_pedido` se rechaza si el resumen no se leyó en un turno anterior.
- En la consola (o en los logs de Render) cada llamada a la API deja una línea con el modelo, los tokens y las herramientas usadas.

Para activarlo en local, poner `ANTHROPIC_API_KEY=sk-ant-…` en `.env`. En Render: **Environment → Add variable** con el mismo nombre.

## Cómo está organizado

```text
agente_telefonico/   El agente (copiado de Smart Bite sin cambios en su lógica)
  interprete.py        Convierte lo que dice el cliente en una intención (AGREGAR, PRECIO, RESERVA, ESTADO…)
  conversacion.py      Máquina de estados de la conversación: qué preguntar según la fase
  herramientas.py      Lo que el agente puede hacer en la base: buscar productos, calcular el total, crear el pedido
  canal_twilio.py      Verifica la firma de Twilio y arma las respuestas TwiML
  views_twilio.py      Webhooks de voz y WhatsApp
  views.py             Simulador web
panel/               Panel en vivo, menú, conversaciones y el comando cargar_demo
operativo/ catalogo/ domicilio/ inventario/ recetas/ restaurantes/ cuentas/ core/
                     Modelos y servicios mínimos de Smart Bite que el agente necesita
config/              Configuración de Django
```

## Pruebas

```powershell
.\.venv\Scripts\python manage.py test agente_telefonico
```

85 pruebas: interpretación de frases, pedidos, domicilios, reservas, estado de pedidos, intentos de cambiar el precio, firmas de Twilio, WhatsApp y voz.

## Llamadas y WhatsApp reales con Twilio (opcional)

Se necesita una cuenta de Twilio, un número con voz y [ngrok](https://ngrok.com/) para que Twilio alcance tu computador.

1. Copia `.env.example` como `.env` y llena `TWILIO_AUTH_TOKEN` (consola de Twilio → Account Info) y `TWILIO_NUMERO` (tu número de Twilio, con `+`). Para WhatsApp de prueba, `TWILIO_WHATSAPP=+14155238886`.
2. En otra terminal: `ngrok http 8000`. Copia la dirección `https://….ngrok-free.app` en `TWILIO_WEBHOOK_BASE` (sin barra final).
3. Ejecuta `.\.venv\Scripts\python manage.py cargar_demo`: conecta los números a la sucursal.
4. Arranca el servidor: `.\.venv\Scripts\python manage.py runserver`.
5. En la consola de Twilio:
   - **Phone Numbers → tu número → Voice:** «A call comes in» → Webhook `https://….ngrok-free.app/agente/twilio/voz/` (HTTP POST). En «Call status changes»: `https://….ngrok-free.app/agente/twilio/voz/estado/`.
   - **Messaging → Try it out → Send a WhatsApp message (Sandbox):** «When a message comes in» → `https://….ngrok-free.app/agente/twilio/whatsapp/` (POST). Únete al sandbox enviando desde tu WhatsApp el código que indica Twilio.
6. Llama a tu número o escribe al WhatsApp del sandbox. La conversación aparece en el panel.

Cada petición de Twilio trae la cabecera `X-Twilio-Signature`; el agente la verifica con el `TWILIO_AUTH_TOKEN` y rechaza (403) cualquier petición que no venga de Twilio. Si ngrok cambia de dirección, actualiza `TWILIO_WEBHOOK_BASE` y los webhooks.

## Desplegar en Render (funciona 24/7)

El repo trae `Dockerfile` y `render.yaml`. Al arrancar, el contenedor aplica las migraciones, carga la demo y levanta gunicorn. La base es SQLite dentro del contenedor: **cada reinicio o redeploy vuelve a dejar solo la demo** (es para demostración).

1. Render → **New → Blueprint** → elegir este repo. Crea el servicio `agente-telefonico` (plan Free, Docker). No pide ninguna variable.
2. Abrir la URL que da Render (`https://agente-telefonico-xxxx.onrender.com`) y entrar con **admin@demo.co / Demo12345**. Por HTTPS el micrófono del simulador funciona también desde el celular.
3. **Mantenerlo despierto:** Render Free duerme el servicio tras 15 minutos sin visitas; al despertar tarda unos 50 s y la demo vuelve a empezar. En [cron-job.org](https://cron-job.org) o UptimeRobot crear un ping cada 10 minutos a `https://…onrender.com/entrar/`.

Twilio es opcional: para conectarlo, agregar en Render `TWILIO_AUTH_TOKEN`, `TWILIO_NUMERO`, `TWILIO_WHATSAPP` y `TWILIO_WEBHOOK_BASE` (la URL de Render) y seguir la sección anterior con esa URL en vez de ngrok.
