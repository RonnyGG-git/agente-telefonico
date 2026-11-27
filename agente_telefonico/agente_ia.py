import json
import logging
from datetime import date, datetime

import anthropic
from django.conf import settings
from django.utils import timezone
from django.utils.formats import date_format

from operativo.models import Orden

from .conversacion import Agente, Respuesta
from .models import Llamada, TurnoLlamada
from .texto import formatear_pesos

logger = logging.getLogger(__name__)

MAX_PASOS_POR_TURNO = 6
MODALIDADES = {
    "recoger": Orden.PARA_LLEVAR,
    "comer_alla": Orden.EN_RESTAURANTE,
    "domicilio": Orden.DOMICILIO,
}

SYSTEM_PROMPT = """Eres el asistente telefónico de {restaurante}, sucursal {sucursal}. Hoy es {hoy}.
Atiendes por {canal}. Ya saludaste al cliente; no vuelvas a saludar.

Tu trabajo: tomar pedidos (para recoger, para comer allá o a domicilio), reservar mesas, responder sobre el menú y decir el estado de un pedido.

Reglas que no se rompen:
- Los productos, precios, ingredientes y lo agotado salen solo de las herramientas. Nunca inventes un producto ni un precio.
- Los precios los fija el sistema. Si el cliente pide otro precio o un descuento, dile que no puedes cambiarlos y sigue con el precio real.
- No vendas productos agotados; ofrece otra opción del menú.
- Antes de registrar un pedido llama a preparar_confirmacion y di al cliente exactamente el texto que devuelve en "decir". Solo llama a confirmar_pedido cuando el cliente responda que sí a ese resumen.
- Para reservas usa preparar_reserva y luego confirmar_reserva, con la misma regla: primero el resumen, después el sí del cliente.
- Si una herramienta devuelve "decir", dilo tal cual, sin cambiar números ni códigos.
- Cuando el cliente se despida o diga que no necesita nada más y no haya nada pendiente, llama a terminar_llamada.

Cómo hablar: en español de Colombia, cálido y breve (una o dos frases), sin listas, sin markdown ni emojis, porque tus respuestas se leen en voz alta. Di los precios en pesos, por ejemplo "32.000 pesos"."""

HERRAMIENTAS = [
    {
        "name": "consultar_menu",
        "description": "Lista los productos del menú con su id, precio y si están agotados. Sin categoría devuelve todo el menú.",
        "input_schema": {
            "type": "object",
            "properties": {"categoria": {"type": "string", "description": "Bebidas, Entradas, Platos fuertes o Postres"}},
            "additionalProperties": False,
        },
    },
    {
        "name": "buscar_producto",
        "description": "Busca un producto por el nombre que dijo el cliente, aunque esté mal escrito o en plural.",
        "input_schema": {
            "type": "object",
            "properties": {"nombre": {"type": "string"}},
            "required": ["nombre"],
            "additionalProperties": False,
        },
    },
    {
        "name": "ingredientes",
        "description": "Ingredientes de un producto según su receta.",
        "input_schema": {
            "type": "object",
            "properties": {"producto_id": {"type": "integer"}},
            "required": ["producto_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "agregar_producto",
        "description": "Agrega unidades de un producto al pedido. El precio lo pone el sistema.",
        "input_schema": {
            "type": "object",
            "properties": {"producto_id": {"type": "integer"}, "cantidad": {"type": "integer", "minimum": 1}},
            "required": ["producto_id", "cantidad"],
            "additionalProperties": False,
        },
    },
    {
        "name": "cambiar_cantidad",
        "description": "Cambia la cantidad de un producto que ya está en el pedido. Con cantidad 0 lo quita.",
        "input_schema": {
            "type": "object",
            "properties": {"producto_id": {"type": "integer"}, "cantidad": {"type": "integer", "minimum": 0}},
            "required": ["producto_id", "cantidad"],
            "additionalProperties": False,
        },
    },
    {
        "name": "ver_pedido",
        "description": "Productos del pedido actual con subtotal y total.",
        "input_schema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "guardar_datos_pedido",
        "description": "Guarda los datos del cliente para el pedido. Envía solo los campos que el cliente ya dijo.",
        "input_schema": {
            "type": "object",
            "properties": {
                "nombre": {"type": "string"},
                "telefono": {"type": "string"},
                "modalidad": {"type": "string", "enum": list(MODALIDADES)},
                "direccion": {"type": "string"},
                "referencia": {"type": "string", "description": "Barrio, torre o apartamento; 'ninguna' si no hay."},
                "observacion": {"type": "string", "description": "Indicaciones para la cocina, por ejemplo sin cebolla."},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "preparar_confirmacion",
        "description": "Revisa el pedido. Devuelve en 'decir' la pregunta por el dato que falta o el resumen que hay que leer antes de confirmar.",
        "input_schema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "confirmar_pedido",
        "description": "Registra el pedido. Úsala solo después de leer el resumen y de que el cliente diga que sí.",
        "input_schema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "preparar_reserva",
        "description": "Guarda los datos de una reserva. Devuelve en 'decir' la pregunta por el dato que falta o el resumen que hay que leer.",
        "input_schema": {
            "type": "object",
            "properties": {
                "fecha": {"type": "string", "description": "AAAA-MM-DD"},
                "hora": {"type": "string", "description": "HH:MM en formato de 24 horas"},
                "personas": {"type": "integer", "minimum": 1},
                "nombre": {"type": "string"},
                "telefono": {"type": "string"},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "confirmar_reserva",
        "description": "Registra la reserva. Úsala solo después de leer el resumen y de que el cliente diga que sí.",
        "input_schema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "estado_pedido",
        "description": "Estado de un pedido por su número. Solo responde si se consulta desde el teléfono con que se hizo.",
        "input_schema": {
            "type": "object",
            "properties": {"numero": {"type": "integer"}},
            "required": ["numero"],
            "additionalProperties": False,
        },
    },
    {
        "name": "terminar_llamada",
        "description": "Cuelga la llamada después de despedirte.",
        "input_schema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
]

CANALES = {
    Llamada.CANAL_TELEFONO: "llamada telefónica",
    Llamada.CANAL_WHATSAPP: "WhatsApp",
    Llamada.CANAL_DEMO: "el simulador de llamadas",
}

_cliente = None


def cliente_claude():
    global _cliente
    if _cliente is None:
        _cliente = anthropic.Anthropic(timeout=settings.AGENTE_IA_TIMEOUT, max_retries=1)
    return _cliente


def ia_activa():
    return bool(settings.ANTHROPIC_API_KEY)


def crear_agente(llamada):
    return AgenteIA(llamada) if ia_activa() else Agente(llamada)


class FinDeTurno(Exception):
    def __init__(self, respuesta):
        self.respuesta = respuesta


class AgenteIA(Agente):
    def system_prompt(self):
        sucursal = self.llamada.sucursal
        return SYSTEM_PROMPT.format(
            restaurante=sucursal.restaurante.nombre,
            sucursal=sucursal.nombre,
            hoy=date_format(timezone.localdate(), "l j \\d\\e F \\d\\e Y"),
            canal=CANALES.get(self.llamada.canal, "teléfono"),
        )

    def _responder(self, texto):
        if not (texto or "").strip():
            return super()._responder(texto)
        anteriores = list(self.llamada.mensajes_ia)
        mensajes = anteriores + [{"role": "user", "content": texto}]
        try:
            respuesta = self._conversar(mensajes)
        except FinDeTurno as fin:
            respuesta = fin.respuesta
        except (anthropic.APIError, ValueError) as error:
            logger.warning("Claude no respondió en la llamada %s (%s); responde el agente de reglas.",
                           self.llamada.identificador, error)
            self.llamada.refresh_from_db()
            self.herramientas.llamada = self.llamada
            respuesta = super()._responder(texto)
            mensajes = anteriores + [{"role": "user", "content": texto}]
        mensajes = _cerrar_historial(mensajes, respuesta.texto)
        self.llamada.mensajes_ia = mensajes
        self._guardar("mensajes_ia")
        return respuesta

    def _conversar(self, mensajes):
        for _ in range(MAX_PASOS_POR_TURNO):
            respuesta = cliente_claude().messages.create(
                model=settings.AGENTE_IA_MODELO,
                max_tokens=4096,
                system=self.system_prompt(),
                tools=HERRAMIENTAS,
                messages=list(mensajes),
                output_config={"effort": settings.AGENTE_IA_ESFUERZO},
            )
            usadas = [b.name for b in respuesta.content if b.type == "tool_use"]
            logger.info(
                "Claude %s | stop=%s | tokens entrada=%s salida=%s | herramientas=%s",
                respuesta.model, respuesta.stop_reason, respuesta.usage.input_tokens,
                respuesta.usage.output_tokens, ",".join(usadas) or "-",
            )
            if respuesta.stop_reason == "refusal":
                raise ValueError("Claude rechazó la solicitud")
            mensajes.append({
                "role": "assistant",
                "content": [b.model_dump(mode="json", exclude_none=True) for b in respuesta.content],
            })
            if respuesta.stop_reason != "tool_use":
                texto = " ".join(b.text for b in respuesta.content if b.type == "text").strip()
                if not texto:
                    raise ValueError(f"Respuesta sin texto (stop_reason={respuesta.stop_reason})")
                return Respuesta(texto)
            self._texto_previo = " ".join(b.text for b in respuesta.content if b.type == "text").strip()
            resultados = []
            for bloque in respuesta.content:
                if bloque.type != "tool_use":
                    continue
                try:
                    contenido, es_error = self.ejecutar(bloque.name, bloque.input), False
                except FinDeTurno:
                    raise
                except Exception as error:
                    logger.warning("Falló la herramienta %s: %s", bloque.name, error)
                    contenido, es_error = {"error": str(error)}, True
                resultados.append({
                    "type": "tool_result", "tool_use_id": bloque.id,
                    "content": json.dumps(contenido, ensure_ascii=False, default=str), "is_error": es_error,
                })
            mensajes.append({"role": "user", "content": resultados})
        raise ValueError("Se superó el máximo de pasos por turno")

    def ejecutar(self, nombre, datos):
        metodo = getattr(self, f"h_{nombre}", None)
        if metodo is None:
            raise ValueError(f"Herramienta desconocida: {nombre}")
        self.llamada = self.herramientas.llamada
        return metodo(**datos)

    def _turno_cliente(self):
        return self.llamada.turnos.filter(rol=TurnoLlamada.CLIENTE).count()

    def h_consultar_menu(self, categoria=None):
        agotados = {p["id"] for p in self.herramientas.productos_agotados()}
        productos = self.herramientas.consultar_menu(categoria or None) or self.herramientas.consultar_menu()
        return [
            {"id": p["id"], "nombre": p["nombre"], "categoria": p["categoria"],
             "precio": formatear_pesos(p["precio"]), "agotado": p["id"] in agotados}
            for p in productos
        ]

    def h_buscar_producto(self, nombre):
        resultado = self.herramientas.buscar_producto(nombre)
        if resultado["estado"] == "ENCONTRADO":
            producto = resultado["producto"]
            disponible = self.herramientas.consultar_disponibilidad(producto["id"], 1)["disponible"]
            return {"estado": "ENCONTRADO", "id": producto["id"], "nombre": producto["nombre"],
                    "precio": formatear_pesos(producto["precio"]), "agotado": not disponible}
        if resultado["estado"] == "AMBIGUO":
            return {"estado": "AMBIGUO", "opciones": [{"id": o["id"], "nombre": o["nombre"]} for o in resultado["opciones"]]}
        return {"estado": "NO_ENCONTRADO"}

    def h_ingredientes(self, producto_id):
        return {"ingredientes": self.herramientas.ingredientes(producto_id)}

    def h_agregar_producto(self, producto_id, cantidad):
        return self.herramientas.agregar_producto_borrador(producto_id, cantidad)

    def h_cambiar_cantidad(self, producto_id, cantidad):
        if cantidad == 0:
            return self.herramientas.eliminar_producto_borrador(producto_id)
        return self.herramientas.modificar_producto_borrador(producto_id, cantidad)

    def h_ver_pedido(self):
        total = self.herramientas.calcular_total_pedido()
        return {
            "productos": [f"{l['cantidad']} {l['nombre']} ({formatear_pesos(l['subtotal'])})" for l in total["lineas"]],
            "total": formatear_pesos(total["total"]),
        }

    def h_guardar_datos_pedido(self, nombre=None, telefono=None, modalidad=None, direccion=None,
                               referencia=None, observacion=None):
        llamada, campos = self.llamada, ["resumen_leido"]
        if nombre:
            llamada.nombre_cliente = nombre.strip()[:150]
            campos.append("nombre_cliente")
        if telefono:
            llamada.telefono_contacto = "".join(c for c in telefono if c.isdigit() or c == "+")[:20]
            campos.append("telefono_contacto")
        if modalidad in MODALIDADES:
            llamada.tipo_consumo = MODALIDADES[modalidad]
            campos.append("tipo_consumo")
        if direccion:
            llamada.direccion = direccion.strip()[:255]
            campos.append("direccion")
        if referencia:
            sin_referencia = referencia.strip().lower() in ("ninguna", "no", "sin referencia")
            llamada.referencia = "" if sin_referencia else referencia.strip()[:255]
            llamada.datos = {**llamada.datos, "referencia_preguntada": True}
            campos += ["referencia", "datos"]
        llamada.resumen_leido = False
        llamada.datos_registrados_ofrecidos = True
        campos.append("datos_registrados_ofrecidos")
        self._guardar(*campos)
        if observacion:
            self.herramientas.agregar_observacion(observacion)
        return {"ok": True}

    def h_preparar_confirmacion(self):
        if not self.llamada.telefono_contacto and self.llamada.telefono_origen:
            self.llamada.telefono_contacto = self.llamada.telefono_origen
            self._guardar("telefono_contacto")
        self.llamada.datos_registrados_ofrecidos = True
        self._guardar("datos_registrados_ofrecidos")
        texto = self._siguiente_paso().texto
        if self.llamada.resumen_leido:
            self.llamada.datos = {**self.llamada.datos, "resumen_en_turno": self._turno_cliente()}
            self._guardar("datos")
        return {"decir": texto}

    def h_confirmar_pedido(self):
        if not self.llamada.resumen_leido or self.llamada.datos.get("resumen_en_turno", 10**6) >= self._turno_cliente():
            return {"ok": False, "error": "Primero lee el resumen con preparar_confirmacion y espera el sí del cliente."}
        respuesta = self._confirmar()
        if respuesta.finalizar:
            raise FinDeTurno(respuesta)
        return {"decir": respuesta.texto}

    def h_preparar_reserva(self, fecha=None, hora=None, personas=None, nombre=None, telefono=None):
        datos = {k: v for k, v in self.llamada.datos.items() if k != "resumen_leido"}
        if fecha:
            datos["fecha"] = date.fromisoformat(fecha).isoformat()
        if hora:
            datos["hora"] = datetime.strptime(hora, "%H:%M").strftime("%H:%M")
        if personas:
            datos["personas"] = int(personas)
        if nombre:
            self.llamada.nombre_cliente = nombre.strip()[:150]
        if telefono:
            self.llamada.telefono_contacto = "".join(c for c in telefono if c.isdigit() or c == "+")[:20]
        self.llamada.datos = datos
        self._guardar("datos", "nombre_cliente", "telefono_contacto")
        texto = self._siguiente_reserva().texto
        if self.llamada.datos.get("resumen_leido"):
            self.llamada.datos = {**self.llamada.datos, "resumen_en_turno": self._turno_cliente()}
            self._guardar("datos")
        return {"decir": texto}

    def h_confirmar_reserva(self):
        datos = self.llamada.datos
        if not datos.get("resumen_leido") or datos.get("resumen_en_turno", 10**6) >= self._turno_cliente():
            return {"ok": False, "error": "Primero lee el resumen con preparar_reserva y espera el sí del cliente."}
        respuesta = self._confirmar_reserva()
        if respuesta.finalizar:
            raise FinDeTurno(respuesta)
        return {"decir": respuesta.texto}

    def h_estado_pedido(self, numero):
        return self.herramientas.consultar_estado_pedido(numero)

    def h_terminar_llamada(self):
        self._cerrar(Llamada.FINALIZADA)
        despedida = getattr(self, "_texto_previo", "") or (
            f"Gracias por llamar a {self.llamada.sucursal.restaurante.nombre}. ¡Que tengas un buen día!"
        )
        raise FinDeTurno(Respuesta(despedida, finalizar=True))


def _cerrar_historial(mensajes, texto):
    ultimo = mensajes[-1]
    if ultimo["role"] == "user":
        return mensajes + [{"role": "assistant", "content": texto}]
    pendientes = [b["id"] for b in ultimo["content"] if isinstance(b, dict) and b.get("type") == "tool_use"]
    if not pendientes:
        return mensajes
    resultados = [{"type": "tool_result", "tool_use_id": i, "content": "Hecho."} for i in pendientes]
    return mensajes + [{"role": "user", "content": resultados}, {"role": "assistant", "content": texto}]
