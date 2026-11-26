from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from agente_telefonico.models import Llamada
from catalogo.models import Producto
from domicilio.models import Domicilio
from operativo.models import Orden, Reserva

SIGUIENTE = {
    Orden.POR_CONFIRMAR: (Orden.PENDIENTE, "Confirmar"),
    Orden.PENDIENTE: (Orden.EN_PREPARACION, "A cocina"),
    Orden.EN_PREPARACION: (Orden.LISTA, "Marcar lista"),
    Orden.LISTA: (Orden.ENTREGADA, "Entregar"),
}
MINUTOS_COCINA = 15


def _datos_en_vivo():
    hoy = timezone.localdate()
    ordenes = list(
        Orden.objects.filter(origen=Orden.ORIGEN_TELEFONO)
        .select_related("cliente", "sucursal")
        .prefetch_related("detalles__producto")
        .order_by("-creado_en")[:12]
    )
    domicilios = {d.orden_id: d for d in Domicilio.objects.filter(orden__in=ordenes)}
    for orden in ordenes:
        orden.domicilio_agente = domicilios.get(orden.pk)
        orden.siguiente = SIGUIENTE.get(orden.estado)
    return {
        "ordenes": ordenes,
        "reservas": Reserva.objects.filter(llamada_telefonica__isnull=False).select_related("mesa").order_by("-creado_en")[:8],
        "llamadas": Llamada.objects.select_related("orden", "reserva").order_by("-creado_en")[:8],
        "kpis": {
            "llamadas_hoy": Llamada.objects.filter(creado_en__date=hoy).count(),
            "activas": Llamada.objects.filter(estado=Llamada.ACTIVA).count(),
            "pedidos_hoy": Orden.objects.filter(origen=Orden.ORIGEN_TELEFONO, creado_en__date=hoy).count(),
            "reservas_hoy": Reserva.objects.filter(llamada_telefonica__isnull=False, creado_en__date=hoy).count(),
        },
    }


@login_required
def inicio(request):
    return render(request, "panel/inicio.html", _datos_en_vivo())


@login_required
def en_vivo(request):
    return render(request, "panel/_en_vivo.html", _datos_en_vivo())


@login_required
def menu(request):
    productos = Producto.objects.select_related("categoria").order_by("categoria__nombre", "nombre")
    return render(request, "panel/menu.html", {"productos": productos})


@login_required
def llamadas(request):
    lista = Llamada.objects.select_related("orden", "reserva").order_by("-creado_en")[:100]
    return render(request, "panel/llamadas.html", {"llamadas": lista})


@login_required
def llamada(request, pk):
    obj = get_object_or_404(Llamada.objects.select_related("orden", "reserva"), pk=pk)
    return render(request, "panel/llamada.html", {"llamada": obj, "turnos": obj.turnos.all()})


@login_required
@require_POST
def avanzar_orden(request, pk):
    orden = get_object_or_404(Orden, pk=pk, origen=Orden.ORIGEN_TELEFONO)
    paso = SIGUIENTE.get(orden.estado)
    if paso is None:
        messages.error(request, "Esa orden ya terminó.")
        return redirect("panel:inicio")
    extra = {}
    if paso[0] == Orden.EN_PREPARACION:
        extra = {"tiempo_estimado_min": MINUTOS_COCINA, "preparacion_iniciada_en": timezone.now()}
    try:
        orden.cambiar_estado(paso[0], **extra)
    except ValidationError as error:
        messages.error(request, error.messages[0])
    else:
        messages.success(request, f"Orden #{orden.pk}: {orden.get_estado_display()}.")
    return redirect("panel:inicio")
