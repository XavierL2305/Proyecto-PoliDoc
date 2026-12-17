from django.contrib import admin
from django.contrib.auth.decorators import login_required
from django.db import connection
from django.http import HttpResponseForbidden, JsonResponse
from django.urls import include, path, re_path
from django.conf import settings
from django.conf.urls.static import static
from django.views.static import serve as static_serve


def health_check(_request):
    """Sonda liviana de disponibilidad para Docker y balanceadores."""
    try:
        with connection.cursor() as cursor:
            cursor.execute('SELECT 1')
            cursor.fetchone()
    except Exception:
        return JsonResponse({'status': 'error', 'db': 'unreachable'}, status=503)
    return JsonResponse({'status': 'ok'})


@login_required
def servir_media_protegido(request, path):
    """Sirve archivos de MEDIA_ROOT en DEBUG=False solo a usuarios con acceso vigente."""
    from documentos.services.configuracion_acceso import (
        obtener_configuracion_acceso,
        usuario_tiene_acceso_sistema,
    )

    if not usuario_tiene_acceso_sistema(request.user, obtener_configuracion_acceso()):
        return HttpResponseForbidden('Acceso restringido.')
    return static_serve(request, path, document_root=settings.MEDIA_ROOT)


urlpatterns = [
    path('health/', health_check, name='health_check'),
    path('admin/', admin.site.urls),
    path('', include('autenticacion.urls')),
    path('documentos/', include('documentos.urls')),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
else:
    _media_prefix = settings.MEDIA_URL.lstrip('/')
    urlpatterns += [
        re_path(rf'^{_media_prefix}(?P<path>.*)$', servir_media_protegido, name='media_protegido'),
    ]
