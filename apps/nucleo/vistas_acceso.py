"""Vistas de ingreso del beneficiario: documento y correo, código y vinculación con su persona."""

from django.contrib import messages
from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_required
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods, require_POST

from . import acceso
from .formularios import CodigoForm, ConfirmarForm, IngresoForm, VincularForm
from .red import ip_cliente

SESION_CORREO = "acceso_correo"
SESION_DOCUMENTO = "acceso_documento"
INACTIVIDAD_BENEFICIARIO = 30 * 60


def _ip(request: HttpRequest) -> str | None:
    return ip_cliente(request)


def _documento(request: HttpRequest) -> tuple[str, str] | None:
    """Tipo y número escritos al ingresar, guardados en la sesión."""
    documento = request.session.get(SESION_DOCUMENTO)
    if not documento:
        return None
    return documento["tipo"], documento["numero"]


def _sin_documento(request: HttpRequest) -> HttpResponse:
    """Sesión sin documento (por ejemplo, iniciada antes de este cambio): ingresar de nuevo."""
    logout(request)
    return redirect("acceso:ingreso")


@require_http_methods(["GET", "POST"])
def ingreso(request: HttpRequest) -> HttpResponse:
    form = IngresoForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        correo = form.cleaned_data["correo"].lower()
        try:
            acceso.solicitar_codigo(correo, _ip(request))
        except acceso.LimiteExcedido as error:
            form.add_error(None, str(error))
        else:
            request.session[SESION_CORREO] = correo
            request.session[SESION_DOCUMENTO] = {
                "tipo": form.cleaned_data["tipo_documento"],
                "numero": acceso.normalizar_documento(form.cleaned_data["numero_documento"]),
            }
            return redirect("acceso:codigo")
    return render(request, "acceso/ingreso.html", {"form": form})


@require_http_methods(["GET", "POST"])
def codigo(request: HttpRequest) -> HttpResponse:
    correo = request.session.get(SESION_CORREO)
    documento = _documento(request)
    if not correo or not documento:
        return redirect("acceso:ingreso")
    tipo, numero = documento
    form = CodigoForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            usuario = acceso.validar_codigo(correo, form.cleaned_data["codigo"])
            acceso.verificar_documento(usuario, tipo, numero, _ip(request))
        except acceso.CodigoInvalido as error:
            form.add_error("codigo", str(error))
        except acceso.DocumentoNoCorresponde as error:
            request.session.pop(SESION_CORREO, None)
            request.session.pop(SESION_DOCUMENTO, None)
            messages.error(request, str(error))
            return redirect("acceso:ingreso")
        else:
            login(request, usuario, backend="django.contrib.auth.backends.ModelBackend")
            request.session.set_expiry(INACTIVIDAD_BENEFICIARIO)
            if hasattr(usuario, "persona"):
                return redirect("portal:inicio")
            if acceso.persona_para_confirmar(tipo, numero, usuario.email):
                return redirect("acceso:confirmar")
            return redirect("acceso:vincular")
    return render(request, "acceso/codigo.html", {"form": form, "correo": correo})


@login_required(login_url="acceso:ingreso")
@require_http_methods(["GET", "POST"])
def confirmar(request: HttpRequest) -> HttpResponse:
    """Su documento y correo ya están registrados en FOEST: confirma con un botón."""
    if hasattr(request.user, "persona"):
        return redirect("portal:inicio")
    documento = _documento(request)
    if documento is None:
        return _sin_documento(request)
    tipo, numero = documento
    persona = acceso.persona_para_confirmar(tipo, numero, request.user.email)
    if persona is None:
        return redirect("acceso:vincular")
    form = ConfirmarForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            acceso.vincular_por_correo(request.user, tipo, numero, _ip(request))
        except acceso.VinculacionRechazada as error:
            form.add_error(None, str(error))
        else:
            messages.success(request, "Bienvenido de nuevo. Su cuenta quedó vinculada.")
            return redirect("portal:inicio")
    return render(
        request,
        "acceso/confirmar.html",
        {
            "form": form,
            "nombre": acceso.ocultar(f"{persona.nombres} {persona.apellidos}"),
            "documento": f"{tipo} {numero}",
        },
    )


@login_required(login_url="acceso:ingreso")
@require_http_methods(["GET", "POST"])
def vincular(request: HttpRequest) -> HttpResponse:
    if hasattr(request.user, "persona"):
        return redirect("portal:inicio")
    documento = _documento(request)
    if documento is None:
        return _sin_documento(request)
    tipo, numero = documento
    form = VincularForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        datos = {k: v for k, v in form.cleaned_data.items() if k != "acepta_tratamiento_datos"}
        datos.update(tipo_documento=tipo, numero_documento=numero)
        try:
            acceso.vincular_persona(request.user, acceso.DatosVinculacion(**datos), _ip(request))
        except acceso.VinculacionRechazada as error:
            form.add_error(None, str(error))
        else:
            messages.success(request, "Su cuenta quedó vinculada.")
            return redirect("portal:inicio")
    return render(
        request,
        "acceso/vincular.html",
        {"form": form, "documento": f"{tipo} {numero}"},
    )


@require_POST
def salir(request: HttpRequest) -> HttpResponse:
    logout(request)
    return redirect("acceso:ingreso")
