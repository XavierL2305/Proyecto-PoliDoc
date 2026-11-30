"""Servicio único de sincronización de jefaturas departamentales."""
import logging

from documentos.models import Departamento
from documentos.services import (
    desasignar_autorizadores_gg,
    reasignar_autorizadores_gg,
    reasignar_pendientes_departamento,
)

logger = logging.getLogger('django_auth_ldap')


def activar_jefatura_departamento(dept, usuario, actor=None):
    """Asigna ``usuario`` como jefe de ``dept`` y activa pasos en espera."""
    if dept is None or usuario is None:
        return
    actor_eff = actor or usuario
    Departamento.objects.filter(jefe=usuario).exclude(pk=dept.pk).update(jefe=None)
    if dept.jefe_id != usuario.id:
        dept.jefe = usuario
        dept.save(update_fields=['jefe'])
        logger.info('Sync jefatura: %s asignado como jefe de %s', usuario.username, dept.nombre)
    if dept.codigo == 'GG':
        reasignar_autorizadores_gg(usuario, actor_eff)
    else:
        reasignar_pendientes_departamento(dept, usuario, actor_eff)


def liberar_aprobaciones_salida(dept, usuario, actor=None):
    """Pasa a espera o reasigna pasos pendientes al salir un jefe de ``dept``."""
    if dept is None or usuario is None:
        return
    actor_eff = actor or usuario
    if dept.codigo == 'GG':
        desasignar_autorizadores_gg(usuario, actor_eff)
    else:
        destino = dept.jefe if (dept.jefe_id and dept.jefe_id != usuario.id) else None
        reasignar_pendientes_departamento(dept, destino, actor_eff)


def sincronizar_jefe_desde_perfil(instance, *, propagate_errors=False):
    """Sincroniza ``Departamento.jefe`` y la cadena de aprobación tras guardar perfil."""
    user = instance.usuario
    dept = instance.departamento
    old_id = getattr(instance, '_old_departamento_id', None)
    old_rol = getattr(instance, '_old_rol', None)
    new_dept_id = dept.id if dept else None

    dejo_de_ser_jefe = (old_rol == 'jefe_departamento' and instance.rol != 'jefe_departamento')
    cambio_depto_anterior = bool(old_id and old_id != new_dept_id and old_rol == 'jefe_departamento')

    if old_id and (dejo_de_ser_jefe or cambio_depto_anterior):
        try:
            old_dept = Departamento.objects.filter(pk=old_id).select_related('jefe').first()
            liberar_aprobaciones_salida(old_dept, user, user)
            if old_dept:
                logger.info('Signal: %s salió de %s', user.username, old_dept.codigo)
        except Exception as exc:
            logger.error('Error gestionando salida de jefe: %s', exc)
            if propagate_errors:
                raise

    if old_id and old_id != new_dept_id:
        Departamento.objects.filter(pk=old_id, jefe=user).update(jefe=None)
        logger.info(
            'Sync profile: %s removido como jefe del depto anterior (id=%s)',
            user.username, old_id,
        )

    if dept is None:
        Departamento.objects.filter(jefe=user).update(jefe=None)
        return

    if instance.rol == 'jefe_departamento':
        Departamento.objects.filter(jefe=user).exclude(pk=dept.pk).update(jefe=None)
        if dept.jefe_id != user.id:
            dept.jefe = user
            dept.save(update_fields=['jefe'])
            logger.info('Sync profile: %s asignado como jefe de %s', user.username, dept.nombre)
    elif dept.jefe_id == user.id:
        dept.jefe = None
        dept.save(update_fields=['jefe'])
        logger.info('Sync profile: %s removido como jefe de %s', user.username, dept.nombre)

    entro_a_jefe = (old_rol != 'jefe_departamento')
    cambio_depto = (old_id != new_dept_id)
    if instance.rol == 'jefe_departamento' and (entro_a_jefe or cambio_depto):
        try:
            if dept.codigo == 'GG':
                reasignar_autorizadores_gg(user, user)
            else:
                reasignar_pendientes_departamento(dept, user, user)
            logger.info('Signal: %s entró como jefe de %s, cadena actualizada', user.username, dept.codigo)
        except Exception as exc:
            logger.error('Error reasignando al nuevo jefe: %s', exc)
            if propagate_errors:
                raise
