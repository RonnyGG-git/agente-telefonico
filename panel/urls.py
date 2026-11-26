from django.urls import path

from . import views

app_name = "panel"

urlpatterns = [
    path("", views.inicio, name="inicio"),
    path("en-vivo/", views.en_vivo, name="en_vivo"),
    path("menu/", views.menu, name="menu"),
    path("conversaciones/", views.llamadas, name="llamadas"),
    path("conversaciones/<int:pk>/", views.llamada, name="llamada"),
    path("ordenes/<int:pk>/estado/", views.avanzar_orden, name="avanzar_orden"),
]
