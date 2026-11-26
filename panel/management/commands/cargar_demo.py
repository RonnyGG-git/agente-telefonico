from decimal import Decimal

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import transaction

from agente_telefonico.models import LineaTelefonica
from catalogo.models import Categoria, Producto
from cuentas.models import ROLES_SISTEMA, Rol, Usuario
from inventario.models import ItemInventario
from operativo.models import Mesa
from recetas.models import ProductoIngrediente
from restaurantes.models import Restaurante, Sucursal

CORREO_ADMIN = "admin@demo.co"
CLAVE_ADMIN = "Demo12345"
LINEA_SIMULADA = "+15550001111"

MENU = [
    ("Entradas", "Empanadas de pipián", "Tres empanadas de papa y maní con ají", "9000"),
    ("Entradas", "Patacón con hogao", "Patacón crocante con hogao casero", "8000"),
    ("Platos fuertes", "Bandeja paisa", "Frijoles, arroz, carne molida, chicharrón, huevo, maduro y arepa", "32000"),
    ("Platos fuertes", "Mute santandereano", "Sopa espesa de maíz con costilla y verduras", "26000"),
    ("Platos fuertes", "Carne oreada", "Carne oreada a la parrilla con papa y yuca", "30000"),
    ("Platos fuertes", "Pechuga a la plancha", "Pechuga con ensalada y papas a la francesa", "24000"),
    ("Bebidas", "Limonada de coco", "Limonada natural con crema de coco", "9000"),
    ("Bebidas", "Jugo de mora en agua", "Jugo natural de mora", "6000"),
    ("Bebidas", "Gaseosa 400 ml", "Gaseosa personal", "4000"),
    ("Postres", "Cuajada con melao", "Cuajada fresca con melao de panela", "8000"),
    ("Postres", "Brevas con arequipe", "Brevas caladas con arequipe", "8000"),
]

INSUMOS = [
    ("Carne molida", "kg", 20, 3),
    ("Chicharrón", "kg", 12, 2),
    ("Pechuga de pollo", "kg", 15, 3),
    ("Plátano verde", "unidad", 60, 10),
    ("Limón", "unidad", 80, 15),
    ("Brevas", "unidad", 0, 10),
]

RECETAS = {
    "Bandeja paisa": [("Carne molida", "0.2"), ("Chicharrón", "0.15")],
    "Pechuga a la plancha": [("Pechuga de pollo", "0.25")],
    "Patacón con hogao": [("Plátano verde", "1")],
    "Limonada de coco": [("Limón", "2")],
    "Brevas con arequipe": [("Brevas", "3")],
}


class Command(BaseCommand):
    help = "Carga el restaurante de demostración La Brasa Criolla con su menú, mesas, inventario y línea telefónica."

    @transaction.atomic
    def handle(self, *args, **options):
        for clave, _ in ROLES_SISTEMA:
            Rol.objects.get_or_create(nombre=clave)
        admin_rol = Rol.objects.get(nombre="ADMINISTRADOR")

        admin = Usuario.objects.filter(email=CORREO_ADMIN).first()
        if admin is None:
            admin = Usuario.objects.create_superuser(CORREO_ADMIN, "Administrador demo", CLAVE_ADMIN, rol=admin_rol)

        restaurante, _ = Restaurante.objects.get_or_create(
            nif="900123456-7",
            defaults={"nombre": "La Brasa Criolla", "email": "contacto@labrasa.co",
                      "direccion": "Calle del Arsenal 10-21, Cartagena", "telefono": "6056601234",
                      "administrador": admin},
        )
        sucursal, _ = Sucursal.objects.get_or_create(
            restaurante=restaurante, nombre="Getsemaní",
            defaults={"direccion": "Calle del Arsenal 10-21", "telefono": "6056601234"},
        )
        admin.restaurante = restaurante
        admin.save(update_fields=["restaurante"])

        for numero, capacidad in ((1, 2), (2, 2), (3, 4), (4, 4), (5, 6), (6, 8)):
            Mesa.objects.get_or_create(sucursal=sucursal, numero=numero, defaults={"capacidad": capacidad})

        productos = {}
        for categoria_nombre, nombre, descripcion, precio in MENU:
            categoria, _ = Categoria.objects.get_or_create(restaurante=restaurante, nombre=categoria_nombre)
            productos[nombre], _ = Producto.objects.get_or_create(
                sucursal=sucursal, nombre=nombre,
                defaults={"categoria": categoria, "descripcion": descripcion, "precio": Decimal(precio)},
            )

        items = {}
        for nombre, unidad, stock, minimo in INSUMOS:
            items[nombre], _ = ItemInventario.objects.get_or_create(
                sucursal=sucursal, nombre=nombre,
                defaults={"unidad_medida": unidad, "stock_actual": stock, "stock_minimo": minimo},
            )
        for producto, ingredientes in RECETAS.items():
            for item, cantidad in ingredientes:
                ProductoIngrediente.objects.get_or_create(
                    producto=productos[producto], item_inventario=items[item],
                    defaults={"cantidad_requerida": Decimal(cantidad)},
                )

        LineaTelefonica.objects.get_or_create(numero=LINEA_SIMULADA, defaults={"sucursal": sucursal})
        conectadas = []
        for numero in (settings.TWILIO_NUMERO, settings.TWILIO_WHATSAPP):
            numero = "".join(c for c in numero if c.isdigit() or c == "+")
            if numero:
                LineaTelefonica.objects.update_or_create(numero=numero, defaults={"sucursal": sucursal, "activa": True})
                conectadas.append(numero)

        self.stdout.write(self.style.SUCCESS(
            f"Listo: {restaurante.nombre} ({sucursal.nombre}) con {len(MENU)} platillos y 6 mesas. "
            f"Entra con {CORREO_ADMIN} / {CLAVE_ADMIN}."
        ))
        for numero in conectadas:
            self.stdout.write(self.style.SUCCESS(f"Número de Twilio {numero} conectado a la sucursal."))
