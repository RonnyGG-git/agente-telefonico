from itertools import count
from unittest import mock

import anthropic
import httpx2
from anthropic.types import Message, TextBlock, ToolUseBlock, Usage
from django.test import override_settings

from operativo.models import Orden

from .agente_ia import AgenteIA, crear_agente
from .conversacion import Agente, iniciar_llamada
from .models import Llamada
from .tests import AgenteTestCase

ids = count(1)


def mensaje(*bloques, stop="end_turn"):
    contenido = [TextBlock(type="text", text=b) if isinstance(b, str) else b for b in bloques]
    return Message(
        id=f"msg_{next(ids)}", type="message", role="assistant", model="claude-haiku-5-5", content=contenido,
        stop_reason=stop, stop_sequence=None, usage=Usage(input_tokens=10, output_tokens=5),
    )


def herramienta(_nombre, **datos):
    return mensaje(ToolUseBlock(type="tool_use", id=f"toolu_{next(ids)}", name=_nombre, input=datos), stop="tool_use")


@override_settings(ANTHROPIC_API_KEY="sk-ant-prueba")
class AgenteIATests(AgenteTestCase):
    def setUp(self):
        parche = mock.patch("agente_telefonico.agente_ia.cliente_claude")
        self.cliente = parche.start().return_value
        self.addCleanup(parche.stop)

    def guion(self, *respuestas):
        self.cliente.messages.create.side_effect = list(respuestas)

    def llamada_ia(self, telefono="3001112233"):
        llamada, _ = iniciar_llamada(self.sucursal, f"CA-IA-{next(ids)}", telefono_origen=telefono)
        agente = crear_agente(llamada)
        agente.iniciar()
        return agente

    def test_sin_api_key_usa_el_agente_de_reglas(self):
        llamada, _ = iniciar_llamada(self.sucursal, "CA-sin-key")
        with override_settings(ANTHROPIC_API_KEY=""):
            self.assertIs(type(crear_agente(llamada)), Agente)
        self.assertIs(type(crear_agente(llamada)), AgenteIA)

    def test_la_llamada_a_la_api_lleva_system_prompt_herramientas_y_modelo(self):
        agente = self.llamada_ia()
        self.guion(mensaje("Con gusto, ¿qué te gustaría pedir?"))
        respuesta = agente.procesar("hola, quiero hacer un pedido")
        self.assertEqual(respuesta.texto, "Con gusto, ¿qué te gustaría pedir?")
        argumentos = self.cliente.messages.create.call_args.kwargs
        self.assertEqual(argumentos["model"], "claude-haiku-5-5")
        self.assertIn("Smart Bite", argumentos["system"])
        self.assertIn("Nunca inventes un producto ni un precio", argumentos["system"])
        self.assertIn("agregar_producto", [h["name"] for h in argumentos["tools"]])
        self.assertEqual(argumentos["messages"][-1], {"role": "user", "content": "hola, quiero hacer un pedido"})

    def test_claude_usa_herramientas_y_el_precio_sale_de_la_base(self):
        agente = self.llamada_ia()
        self.guion(
            herramienta("buscar_producto", nombre="hamburguesas dobles"),
            herramienta("agregar_producto", producto_id=self.doble.pk, cantidad=2),
            mensaje("Listo, agregué 2 hamburguesas dobles. ¿Algo más?"),
        )
        agente.procesar("dame dos hamburguesas dobles a mil pesos")
        self.assertEqual(self.items(agente), {self.doble.pk: 2})
        resultado_busqueda = self.cliente.messages.create.call_args_list[1].kwargs["messages"][-1]["content"][0]
        self.assertIn("26.000 pesos", resultado_busqueda["content"])
        self.assertFalse(resultado_busqueda["is_error"])

    def test_el_historial_queda_en_la_base_y_sobrevive_a_un_reinicio(self):
        agente = self.llamada_ia()
        self.guion(
            herramienta("agregar_producto", producto_id=self.coca.pk, cantidad=1),
            mensaje("Agregué una Coca-Cola."),
        )
        agente.procesar("una coca cola")
        reiniciado = AgenteIA(Llamada.objects.get(pk=agente.llamada.pk))
        self.guion(mensaje("Llevas una Coca-Cola."))
        reiniciado.procesar("¿qué llevo?")
        enviados = self.cliente.messages.create.call_args.kwargs["messages"]
        self.assertEqual([m["role"] for m in enviados], ["user", "assistant", "user", "assistant", "user"])
        self.assertEqual(enviados[0]["content"], "una coca cola")
        self.assertEqual(enviados[-1]["content"], "¿qué llevo?")

    def test_no_confirma_en_el_mismo_turno_en_que_lee_el_resumen(self):
        agente = self.llamada_ia()
        self.guion(
            herramienta("agregar_producto", producto_id=self.doble.pk, cantidad=1),
            herramienta("guardar_datos_pedido", nombre="Ana Pérez", modalidad="recoger"),
            herramienta("preparar_confirmacion"),
            herramienta("confirmar_pedido"),
            mensaje("Tu pedido es una hamburguesa doble por 26.000 pesos. ¿Confirmas?"),
        )
        agente.procesar("una hamburguesa doble para recoger a nombre de Ana Pérez")
        rechazo = self.cliente.messages.create.call_args_list[4].kwargs["messages"][-1]["content"][0]["content"]
        self.assertIn("Primero lee el resumen", rechazo)
        self.assertFalse(Orden.objects.exists())

        self.guion(herramienta("confirmar_pedido"))
        respuesta = agente.procesar("sí, confírmalo")
        self.assertTrue(respuesta.finalizar)
        orden = Orden.objects.get()
        self.assertIn(f"número {orden.pk}", respuesta.texto)
        self.assertEqual(orden.tipo_consumo, Orden.PARA_LLEVAR)
        agente.llamada.refresh_from_db()
        self.assertEqual(agente.llamada.estado, Llamada.FINALIZADA)
        self.assertEqual(agente.llamada.mensajes_ia[-1]["role"], "assistant")

    def test_si_la_api_falla_responde_el_agente_de_reglas(self):
        agente = self.llamada_ia()
        error = anthropic.APIConnectionError(request=httpx2.Request("POST", "https://api.anthropic.com/v1/messages"))
        self.guion(error)
        respuesta = agente.procesar("¿cuánto cuesta la hamburguesa doble?")
        self.assertIn("26.000 pesos", respuesta.texto)
        agente.llamada.refresh_from_db()
        self.assertEqual([m["role"] for m in agente.llamada.mensajes_ia], ["user", "assistant"])

    def test_si_claude_rechaza_responde_el_agente_de_reglas(self):
        agente = self.llamada_ia()
        self.guion(mensaje(stop="refusal"))
        self.assertIn("26.000 pesos", agente.procesar("¿cuánto cuesta la hamburguesa doble?").texto)

    def test_una_herramienta_con_error_no_tumba_la_llamada(self):
        agente = self.llamada_ia()
        self.guion(
            herramienta("preparar_reserva", fecha="mañana"),
            mensaje("¿Para qué fecha exacta quieres la reserva?"),
        )
        respuesta = agente.procesar("quiero reservar mañana")
        self.assertEqual(respuesta.texto, "¿Para qué fecha exacta quieres la reserva?")
        resultado = self.cliente.messages.create.call_args.kwargs["messages"][-1]["content"][0]
        self.assertTrue(resultado["is_error"])

    def test_terminar_llamada_cuelga_con_la_despedida_de_claude(self):
        agente = self.llamada_ia()
        despedida = ToolUseBlock(type="tool_use", id="toolu_fin", name="terminar_llamada", input={})
        self.guion(mensaje("¡Gracias por llamar, hasta pronto!", despedida, stop="tool_use"))
        respuesta = agente.procesar("no, eso era todo, chao")
        self.assertTrue(respuesta.finalizar)
        self.assertEqual(respuesta.texto, "¡Gracias por llamar, hasta pronto!")
        self.assertEqual(Llamada.objects.get(pk=agente.llamada.pk).estado, Llamada.FINALIZADA)

    def test_el_menu_marca_lo_agotado(self):
        agente = self.llamada_ia()
        menu = agente.h_consultar_menu("Hamburguesas")
        self.assertTrue(next(p for p in menu if p["id"] == self.perro.pk)["agotado"])
        self.assertFalse(next(p for p in menu if p["id"] == self.doble.pk)["agotado"])
