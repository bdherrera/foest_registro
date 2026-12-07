"""Vistas de ingreso del beneficiario: correo, código y vinculación con su documento."""

from django.contrib import messages
from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_required
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods, require_POST

from . import acceso
from .formularios import CodigoForm, ConfirmarForm, CorreoForm, VincularForm

SESION_CORREO = "acceso_correo"
INACTIVIDAD_BENEFICIARIO = 30 * 60


def _ip(request: HttpRequest) -> str | None:
    return request.META.get("REMOTE_ADDR")


@require_http_methods(["GET", "POST"])
def ingreso(request: HttpRequest) -> HttpResponse:
    form = CorreoForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        correo = form.cleaned_data["correo"].lower()
        try:
            acceso.solicitar_codigo(correo, _ip(request))
        except acceso.LimiteExcedido as error:
            form.add_error(None, str(error))
        else:
            request.session[SESION_CORREO] = correo
            return redirect("acceso:codigo")
    return render(request, "acceso/ingreso.html", {"form": form})


@require_http_methods(["GET", "POST"])
def codigo(request: HttpRequest) -> HttpResponse:
    correo = request.session.get(SESION_CORREO)
    if not correo:
        return redirect("acceso:ingreso")
    form = CodigoForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            usuario = acceso.validar_codigo(correo, form.cleaned_data["codigo"])
        except acceso.CodigoInvalido as error:
            form.add_error("codigo", str(error))
        else:
            login(request, usuario, backend="django.contrib.auth.backends.ModelBackend")
            request.session.set_expiry(INACTIVIDAD_BENEFICIARIO)
            if hasattr(usuario, "persona"):
                return redirect("portal:inicio")
            if acceso.persona_por_correo(usuario.email):
                return redirect("acceso:confirmar")
            return redirect("acceso:vincular")
    return render(request, "acceso/codigo.html", {"form": form, "correo": correo})


@login_required(login_url="acceso:ingreso")
@require_http_methods(["GET", "POST"])
def confirmar(request: HttpRequest) -> HttpResponse:
    """Su correo ya está registrado en FOEST: confirma con un botón, sin llenar el formulario."""
    if hasattr(request.user, "persona"):
        return redirect("portal:inicio")
    persona = acceso.persona_por_correo(request.user.email)
    if persona is None:
        return redirect("acceso:vincular")
    form = ConfirmarForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            acceso.vincular_por_correo(request.user, _ip(request))
        except acceso.VinculacionRechazada as error:
            form.add_error(None, str(error))
        else:
            messages.success(request, "Bienvenido de nuevo. Su cuenta quedó vinculada.")
            return redirect("portal:inicio")
    numero = persona.numero_documento
    return render(
        request,
        "acceso/confirmar.html",
        {
            "form": form,
            "nombre": acceso.ocultar(f"{persona.nombres} {persona.apellidos}"),
            "documento": f"{persona.tipo_documento} {'*' * max(len(numero) - 4, 0)}{numero[-4:]}",
        },
    )


@login_required(login_url="acceso:ingreso")
@require_http_methods(["GET", "POST"])
def vincular(request: HttpRequest) -> HttpResponse:
    if hasattr(request.user, "persona"):
        return redirect("portal:inicio")
    form = VincularForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        datos = {k: v for k, v in form.cleaned_data.items() if k != "acepta_tratamiento_datos"}
        try:
            acceso.vincular_persona(request.user, acceso.DatosVinculacion(**datos), _ip(request))
        except acceso.VinculacionRechazada as error:
            form.add_error(None, str(error))
        else:
            messages.success(request, "Su cuenta quedó vinculada.")
            return redirect("portal:inicio")
    return render(request, "acceso/vincular.html", {"form": form})


@require_POST
def salir(request: HttpRequest) -> HttpResponse:
    logout(request)
    return redirect("acceso:ingreso")
