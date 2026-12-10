import logging
from django.contrib.auth.signals import user_logged_in, user_logged_out
from django.dispatch import receiver
from django.db.models.signals import post_delete, post_save, pre_save
from django.contrib.auth.models import User

from auditoria.services import registrar_login, registrar_logout
from auditoria.middleware import get_client_ip
from .models import Notificacion, PerfilUsuario
from documentos.cache_utils import invalidar_conteo_notificaciones
from documentos.models import Departamento

logger = logging.getLogger(__name__)


@receiver(user_logged_in)
def on_user_logged_in(sender, request, user, **kwargs):
    """Signal para registrar login de usuario"""
    try:
        # Obtener IP: primero del middleware, luego del request como fallback
        ip = get_client_ip()
        if not ip and request:
            x_forwarded = request.META.get('HTTP_X_FORWARDED_FOR')
            if x_forwarded:
                ip = x_forwarded.split(',')[0].strip()
            else:
                ip = request.META.get('REMOTE_ADDR')
        
        registrar_login(
            usuario=user,
            ip_address=ip,
            user_agent=request.META.get('HTTP_USER_AGENT') if request else None
        )
        logger.debug(f"Signal login: {user.username} | IP: {ip}")
    except Exception as e:
        logger.error(f"Error en signal login para {user.username}: {e}")


@receiver(user_logged_out)
def on_user_logged_out(sender, request, user, **kwargs):
    """Signal para registrar logout de usuario"""
    try:
        # Obtener IP: primero del middleware, luego del request como fallback
        ip = get_client_ip()
        if not ip and request:
            x_forwarded = request.META.get('HTTP_X_FORWARDED_FOR')
            if x_forwarded:
                ip = x_forwarded.split(',')[0].strip()
            else:
                ip = request.META.get('REMOTE_ADDR')
        
        registrar_logout(
            usuario=user,
            ip_address=ip
        )
        logger.debug(f"Signal logout: {user.username} | IP: {ip}")
    except Exception as e:
        logger.error(f"Error en signal logout para {user.username}: {e}")


@receiver(post_save, sender=User)
def sync_departamento_jefe(sender, instance, **kwargs):
    """
    Cuando se guarda un usuario, sincronizar Departamento.jefe
    con su PerfilUsuario.rol (omitiendo updates triviales como ``last_login``
    y sin desplazar una jefatura ya ocupada por otro usuario).
    """
    update_fields = kwargs.get('update_fields')
    if update_fields is not None and set(update_fields).issubset({'last_login'}):
        return

    try:
        perfil = instance.perfil
    except Exception:
        return  # No tiene perfil

    dept = perfil.departamento
    if dept is None:
        return  # No tiene departamento

    if perfil.rol == 'jefe_departamento':
        if dept.jefe_id is None:
            dept.jefe = instance
            dept.save(update_fields=['jefe'])
            logger.info(f"Sync: {instance.username} asignado como jefe de {dept.nombre}")
    elif dept.jefe_id == instance.id:
        dept.jefe = None
        dept.save(update_fields=['jefe'])
        logger.info(f"Sync: {instance.username} removido como jefe de {dept.nombre}")


@receiver(pre_save, sender=PerfilUsuario)
def capture_old_departamento(sender, instance, **kwargs):
    """Capture the old departamento_id and rol before saving."""
    if instance.pk:
        try:
            old = PerfilUsuario.objects.get(pk=instance.pk)
            instance._old_departamento_id = old.departamento_id
            instance._old_rol = old.rol
        except PerfilUsuario.DoesNotExist:
            instance._old_departamento_id = None
            instance._old_rol = None
    else:
        instance._old_departamento_id = None
        instance._old_rol = None


@receiver(post_save, sender=PerfilUsuario)
def sync_departamento_jefe_from_profile(sender, instance, **kwargs):
    """Delega en el servicio central de jefaturas la sincronización de perfil."""
    from autenticacion.services.jefaturas import sincronizar_jefe_desde_perfil

    sincronizar_jefe_desde_perfil(
        instance,
        propagate_errors=bool(getattr(instance, '_propagar_error_jefatura', False)),
    )


def _invalidar_cache_notificaciones(sender, instance, **kwargs):
    invalidar_conteo_notificaciones(getattr(instance, 'usuario_id', None))


post_save.connect(_invalidar_cache_notificaciones, sender=Notificacion, weak=False)
post_delete.connect(_invalidar_cache_notificaciones, sender=Notificacion, weak=False)
