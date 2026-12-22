from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.views.decorators.http import require_POST

from documentos.cache_utils import (
    guardar_conteo_notificaciones,
    invalidar_conteo_notificaciones,
    obtener_conteo_notificaciones,
)

from .models import Notificacion
from .services.presencia import obtener_aviso_mantenimiento, registrar_presencia


def conteo_no_leidas(usuario) -> int:
    """Devuelve el conteo de notificaciones no leídas usando caché Redis fail-open."""
    if usuario is None or not getattr(usuario, 'is_authenticated', False):
        return 0
    en_cache = obtener_conteo_notificaciones(usuario.id)
    if en_cache is not None:
        return en_cache
    total = Notificacion.objects.filter(usuario=usuario, leida=False).count()
    guardar_conteo_notificaciones(usuario.id, total)
    return total


@login_required
def api_notificaciones(request):
    """API para obtener el conteo ligero o la lista de notificaciones del usuario."""
    raw_idle = (request.GET.get('idle_s') or '').strip()
    idle_s = None
    if raw_idle:
        try:
            idle_val = int(raw_idle)
            if idle_val >= 0:
                idle_s = idle_val
        except (TypeError, ValueError):
            idle_s = None

    raw_ruta = (request.GET.get('ruta') or '').strip()[:200]
    ruta = raw_ruta if raw_ruta.startswith('/') else ''
    registrar_presencia(request.user.id, path=ruta, idle_segundos=idle_s, forzar=True)
    mantenimiento = obtener_aviso_mantenimiento()

    no_leidas = conteo_no_leidas(request.user)
    if (request.GET.get('solo_conteo') or '').strip().lower() in ('1', 'true'):
        return JsonResponse({'no_leidas': no_leidas, 'mantenimiento': mantenimiento})

    notificaciones = (
        Notificacion.objects
        .filter(usuario=request.user)
        .select_related('departamento', 'documento')[:20]
    )
    user_departamento = getattr(request.user.perfil, 'departamento', None)

    data = {
        'notificaciones': [
            {
                'id': n.id,
                'titulo': n.titulo,
                'mensaje': n.mensaje,
                'tipo': n.tipo,
                'leida': n.leida,
                'url_accion': n.url_accion,
                'fecha_creacion': n.fecha_creacion.strftime('%d/%m/%Y %H:%M'),
                'es_de_otro_departamento': (
                    n.departamento is not None and
                    user_departamento is not None and
                    n.departamento != user_departamento and
                    not (n.documento and n.documento.clasificacion == 'publico')
                ),
            }
            for n in notificaciones
        ],
        'no_leidas': no_leidas,
        'mantenimiento': mantenimiento,
    }

    return JsonResponse(data)


@login_required
@require_POST
def api_marcar_leida(request, notificacion_id):
    """Marcar una notificación como leída"""
    try:
        notificacion = Notificacion.objects.get(id=notificacion_id, usuario=request.user)
        notificacion.marcar_como_leida()
        return JsonResponse({'status': 'ok'})
    except Notificacion.DoesNotExist:
        return JsonResponse({'status': 'error', 'message': 'Notificación no encontrada'}, status=404)


@login_required
@require_POST
def api_marcar_todas_leidas(request):
    """Marcar todas las notificaciones como leídas"""
    Notificacion.objects.filter(usuario=request.user, leida=False).update(leida=True)
    invalidar_conteo_notificaciones(request.user.id)
    return JsonResponse({'status': 'ok'})


def crear_notificacion(usuario, titulo, mensaje, tipo='sistema', url_accion=''):
    """Función helper para crear notificaciones"""
    Notificacion.objects.create(
        usuario=usuario,
        titulo=titulo,
        mensaje=mensaje,
        tipo=tipo,
        url_accion=url_accion
    )
