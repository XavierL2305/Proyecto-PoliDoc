"""Vistas y formulario del panel de Control de Acceso y Lanzamiento."""
from __future__ import annotations

import logging

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import HttpResponseForbidden
from django.shortcuts import redirect, render

from auditoria.middleware import get_client_ip, resolver_ip_cliente

from .services.configuracion_acceso import (
    MENSAJE_DEFAULT_ACCESO,
    MODULOS_SISTEMA,
    PRESET_PILOTO_JEFATURAS,
    PRESET_PRODUCCION_COMPLETA,
    ROLES_ACCESO_OPCIONES,
    guardar_configuracion_acceso,
    obtener_configuracion_acceso,
)

logger = logging.getLogger(__name__)


class ConfiguracionAccesoForm(forms.Form):
    """Formulario validado para controlar roles y módulos habilitados."""

    roles_acceso_permitidos = forms.MultipleChoiceField(
        choices=ROLES_ACCESO_OPCIONES,
        required=False,
    )
    permitir_estrategicos_y_delegados = forms.BooleanField(required=False)
    mensaje_acceso_restringido = forms.CharField(
        required=False,
        max_length=300,
        widget=forms.Textarea(attrs={'rows': 2}),
    )
    modulo_dpr = forms.BooleanField(required=False)
    modulo_indicadores = forms.BooleanField(required=False)
    modulo_contexto = forms.BooleanField(required=False)
    modulo_otros_documentos = forms.BooleanField(required=False)
    modulo_formatos = forms.BooleanField(required=False)
    modulo_lista_maestra = forms.BooleanField(required=False)
    modulo_programa_revision = forms.BooleanField(required=False)
    modulo_minutas = forms.BooleanField(required=False)
    modulo_organigrama = forms.BooleanField(required=False)
    modulo_mapa_procesos = forms.BooleanField(required=False)
    aplicar_modulos_a_admin = forms.BooleanField(required=False)

    def to_service_dict(self) -> dict:
        data = self.cleaned_data
        roles = list(data.get('roles_acceso_permitidos') or [])
        if 'administrador' not in roles:
            roles.insert(0, 'administrador')
        salida = {
            'roles_acceso_permitidos': roles,
            'permitir_estrategicos_y_delegados': bool(
                data.get('permitir_estrategicos_y_delegados')
            ),
            'mensaje_acceso_restringido': (
                (data.get('mensaje_acceso_restringido') or '').strip()
                or MENSAJE_DEFAULT_ACCESO
            ),
            'aplicar_modulos_a_admin': bool(data.get('aplicar_modulos_a_admin')),
        }
        for mod in MODULOS_SISTEMA:
            campo = mod['clave']
            attr = mod['campo']
            salida[attr] = bool(data.get(attr))
            _ = campo
        return salida


def _es_admin(usuario) -> bool:
    if not usuario or not getattr(usuario, 'is_authenticated', False):
        return False
    if getattr(usuario, 'is_superuser', False):
        return True
    perfil = getattr(usuario, 'perfil', None)
    return bool(perfil and perfil.es_administrador)


def _auditar_evento_acceso(request, *, accion: str, mensaje: str, detalles=None):
    try:
        from auditoria.services import registrar_log_iso

        registrar_log_iso(
            usuario=request.user,
            accion_tipo=accion,
            accion_categoria='configuracion',
            recurso_tipo='configuracion_acceso',
            recurso_id='1',
            recurso_codigo='ACC-CFG',
            recurso_nombre='Control de Acceso y Lanzamiento',
            detalles=detalles or {},
            resultado_exitoso=True,
            resultado_mensaje=mensaje,
            ip_address=get_client_ip() or resolver_ip_cliente(request),
            user_agent=request.META.get('HTTP_USER_AGENT', ''),
        )
    except Exception as exc:  # noqa: BLE001
        logger.error('Auditoría %s: %s', accion, exc)


def _initial_desde_cfg(cfg) -> dict:
    return {
        'roles_acceso_permitidos': list(cfg.roles_acceso_permitidos),
        'permitir_estrategicos_y_delegados': cfg.permitir_estrategicos_y_delegados,
        'mensaje_acceso_restringido': cfg.mensaje_acceso_restringido,
        'modulo_dpr': cfg.modulo_dpr,
        'modulo_indicadores': cfg.modulo_indicadores,
        'modulo_contexto': cfg.modulo_contexto,
        'modulo_otros_documentos': cfg.modulo_otros_documentos,
        'modulo_formatos': cfg.modulo_formatos,
        'modulo_lista_maestra': cfg.modulo_lista_maestra,
        'modulo_programa_revision': cfg.modulo_programa_revision,
        'modulo_minutas': cfg.modulo_minutas,
        'modulo_organigrama': cfg.modulo_organigrama,
        'modulo_mapa_procesos': cfg.modulo_mapa_procesos,
        'aplicar_modulos_a_admin': cfg.aplicar_modulos_a_admin,
    }


@login_required(login_url='/login/')
def configuracion_acceso(request):
    """Panel de administración para controlar roles con acceso y módulos activos."""
    if not _es_admin(request.user):
        return HttpResponseForbidden('Solo los administradores pueden configurar el Control de Acceso.')

    cfg = obtener_configuracion_acceso()

    if request.method == 'POST':
        accion = (request.POST.get('accion') or 'guardar').strip()
        if accion == 'preset_piloto':
            _, diff = guardar_configuracion_acceso(PRESET_PILOTO_JEFATURAS, request.user)
            _auditar_evento_acceso(
                request,
                accion='configurar_acceso_piloto',
                mensaje='Aplicado preset Piloto Jefaturas (DPR, Indicadores y Contexto Anual)',
                detalles={'preset': 'piloto_jefaturas', 'cambios': diff},
            )
            messages.success(
                request,
                'Preset "Piloto Jefaturas" activado: solo Jefes/GG/SGC/AI/Admin pueden ingresar y los módulos visibles son DPR, Indicadores y Contexto Anual.',
            )
            return redirect('documentos:configuracion_acceso')

        if accion == 'preset_completo':
            _, diff = guardar_configuracion_acceso(PRESET_PRODUCCION_COMPLETA, request.user)
            _auditar_evento_acceso(
                request,
                accion='configurar_acceso_completo',
                mensaje='Aplicado preset Producción Completa (todos los roles y módulos habilitados)',
                detalles={'preset': 'produccion_completa', 'cambios': diff},
            )
            messages.success(
                request,
                'Preset "Producción Completa" activado: todos los roles y módulos están habilitados.',
            )
            return redirect('documentos:configuracion_acceso')

        form = ConfiguracionAccesoForm(request.POST)
        if form.is_valid():
            _, diff = guardar_configuracion_acceso(form.to_service_dict(), request.user)
            _auditar_evento_acceso(
                request,
                accion='configurar_acceso',
                mensaje='Política de control de acceso y módulos actualizada',
                detalles={'cambios': diff},
            )
            messages.success(request, 'Control de Acceso y módulos actualizados correctamente.')
            return redirect('documentos:configuracion_acceso')
        messages.error(request, 'Revisa los campos marcados antes de guardar.')
    else:
        form = ConfiguracionAccesoForm(initial=_initial_desde_cfg(cfg))

    modulos_estado = [
        {**m, 'activo': bool(form[m['campo']].value())}
        for m in MODULOS_SISTEMA
    ]
    return render(request, 'documentos/configuracion/acceso_config.html', {
        'cfg': cfg,
        'form': form,
        'roles_opciones': ROLES_ACCESO_OPCIONES,
        'modulos_estado': modulos_estado,
    })
