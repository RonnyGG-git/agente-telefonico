from django.contrib import admin

from catalogo.models import Categoria, Producto
from cuentas.models import Rol, Usuario
from domicilio.models import Domicilio
from inventario.models import ItemInventario
from operativo.models import Cliente, Mesa, Orden, Reserva
from recetas.models import ProductoIngrediente
from restaurantes.models import Restaurante, Sucursal

for modelo in (Categoria, Producto, Rol, Usuario, Domicilio, ItemInventario, Cliente, Mesa, Reserva,
               ProductoIngrediente, Restaurante, Sucursal):
    admin.site.register(modelo)


@admin.register(Orden)
class OrdenAdmin(admin.ModelAdmin):
    list_display = ("id", "estado", "origen", "tipo_consumo", "cliente", "creado_en")
    list_filter = ("estado", "origen", "tipo_consumo")
