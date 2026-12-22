"""Middlewares de autenticación: cédula obligatoria y control de acceso por etapa."""

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import logout
from django.http import JsonResponse
from django.shortcuts import redirect
from django.urls import Resolver404, resolve, reverse

#: Prefijos exentos (además de cualquier ruta que contenga ``/api/``).
EXENTOS = (
    '/perfil/',
    '/logout/',
    '/login/',
    '/health/',
    '/admin/',
    '/static/',
    '/media/',
)

EXENTOS_ACCESO = (
    '/login/',
    '/logout/',
    '/health/',
    '/admin/',
    '/static/',
    '/media/',
)

EXENTOS_PRESENCIA = (
    '/static/',
    '/media/',
    '/health/',
    '/login/',
    '/logout/',
)


class PresenciaUsuarioMiddleware:
    """Registra presencia ligera en caché Redis para usuarios autenticados."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if (
            request.user.is_authenticated
            and request.method != 'OPTIONS'
            and '/api/' not in request.path_info
            and not request.path_info.startswith(EXENTOS_PRESENCIA)
        ):
            from .services.presencia import registrar_presencia

            registrar_presencia(request.user.id, path=request.path_info)
        return self.get_response(request)


class ControlAccesoModulosMiddleware:
    """Aplica la política de ``ConfiguracionAcceso`` (roles y módulos habilitados)."""

    def __init__(self, get_response):
        self.get_response = get_response

    @staticmethod
    def _es_api(request) -> bool:
        return (
            '/api/' in request.path_info
            or request.headers.get('X-Requested-With') == 'XMLHttpRequest'
            or 'application/json' in (request.headers.get('Accept') or '')
        )

    def __call__(self, request):
        if not request.user.is_authenticated or request.method == 'OPTIONS':
            return self.get_response(request)

        if request.path_info == '/' or request.path_info.startswith(EXENTOS_ACCESO):
            return self.get_response(request)

        from documentos.services.configuracion_acceso import (
            modulo_de_peticion,
            modulo_habilitado_para_usuario,
            obtener_configuracion_acceso,
            usuario_tiene_acceso_sistema,
        )

        cfg = obtener_configuracion_acceso()
        if not usuario_tiene_acceso_sistema(request.user, cfg):
            if self._es_api(request):
                return JsonResponse(
                    {'ok': False, 'error': cfg.mensaje_acceso_restringido},
                    status=403,
                )
            logout(request)
            messages.warning(request, cfg.mensaje_acceso_restringido)
            return redirect(reverse('autenticacion:login'))

        match = getattr(request, 'resolver_match', None)
        if match is None:
            try:
                match = resolve(request.path_info)
            except Resolver404:
                match = None

        if match is not None:
            modulo = modulo_de_peticion(match.url_name or '', match.kwargs or {})
            if modulo and not modulo_habilitado_para_usuario(request.user, modulo, cfg):
                msg_mod = 'Este módulo no está habilitado en la etapa actual del sistema.'
                if self._es_api(request):
                    return JsonResponse({'ok': False, 'error': msg_mod}, status=403)
                messages.info(request, msg_mod)
                return redirect(reverse('autenticacion:dashboard'))

        return self.get_response(request)


class CedulaObligatoriaMiddleware:
    """Redirige al perfil si el usuario autenticado no tiene cédula.

    Por defecto está apagado (``EXIGIR_CEDULA_PERFIL=False``). Exime las rutas
    de autenticación/perfil, estáticos, admin y **todas** las APIs (incluidas
    las de ``/documentos/api/...``), y además a superusuarios y
    administradores de POLIDOC.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if not getattr(settings, 'EXIGIR_CEDULA_PERFIL', False):
            return self.get_response(request)

        if not request.user.is_authenticated:
            return self.get_response(request)

        if request.method == 'OPTIONS':
            return self.get_response(request)

        if request.user.is_superuser:
            return self.get_response(request)

        if request.path_info == '/' or '/api/' in request.path or request.path.startswith(EXENTOS):
            return self.get_response(request)

        perfil = getattr(request.user, 'perfil', None)
        if perfil is None or getattr(perfil, 'es_administrador', False):
            return self.get_response(request)

        if (perfil.cedula_identidad or '').strip():
            return self.get_response(request)

        messages.warning(
            request,
            'Completa tu cédula de identidad para continuar.',
        )
        return redirect(reverse('autenticacion:perfil'))
