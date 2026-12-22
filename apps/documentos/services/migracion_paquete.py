"""Exportación e importación selectiva de paquetes portables (.zip) para producción."""
from __future__ import annotations

import json
import os
import posixpath
import zipfile
from decimal import Decimal
from pathlib import Path
from typing import Any

from django.conf import settings
from django.contrib.auth.models import User
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime

FORMATO_PAQUETE_VERSION = 1
CODIGOS_DOCUMENTOS_OFICIALES_EXTRA: tuple[str, ...] = (
    'SGC-ORG-001',
    'FS-MAP-001',
    'SGC-PRG-001',
    'FAC-PRE-004',
)


def _date_iso(val) -> str | None:
    return val.isoformat() if val else None


def _dt_iso(val) -> str | None:
    return val.isoformat() if val else None


def _dec_str(val) -> str | None:
    return str(val) if val is not None else None


def _parse_date_opt(raw: Any):
    return parse_date(raw) if raw else None


def _parse_dt_opt(raw: Any):
    return parse_datetime(raw) if raw else None


def _parse_dec_opt(raw: Any):
    if raw is None or raw == '':
        return None
    return Decimal(str(raw))


def _ruta_segura_zip(rel_path: str) -> str:
    norm = posixpath.normpath((rel_path or '').replace('\\', '/')).lstrip('/')
    if not norm or norm == '.' or norm.startswith('..') or ':' in norm:
        raise ValueError(f'Ruta de archivo insegura en paquete: {rel_path!r}')
    return norm


def seleccionar_documentos_produccion(
    *,
    empresas: tuple[str, ...] | list[str] = ('FS',),
    propietarios: tuple[str, ...] | list[str] = ('acastellano',),
    codigos_extra: tuple[str, ...] | list[str] = CODIGOS_DOCUMENTOS_OFICIALES_EXTRA,
):
    """QuerySet con los documentos incluidos en el paquete de migración."""
    from ..models import Documento

    q = Q()
    emp_clean = [str(e).strip() for e in (empresas or ()) if str(e).strip()]
    prop_clean = [str(p).strip() for p in (propietarios or ()) if str(p).strip()]
    cod_clean = [str(c).strip() for c in (codigos_extra or ()) if str(c).strip()]

    if emp_clean:
        q |= Q(departamento__empresa__codigo__in=emp_clean)
    if prop_clean:
        q |= Q(propietario__username__in=prop_clean)
    if cod_clean:
        q |= Q(codigo__in=cod_clean)

    if not q:
        return Documento.objects.none()

    return (
        Documento.objects.filter(q)
        .select_related(
            'tipo',
            'departamento',
            'departamento__empresa',
            'propietario',
            'aprobado_por',
            'plantilla_origen',
            'periodo_vigencia',
            'periodo_retencion',
        )
        .prefetch_related(
            'documentos_relacionados',
            'departamentos_afectados',
            'responsables',
        )
        .distinct()
        .order_by('codigo')
    )


def _registrar_media(archivos_media: dict[str, Path], field_file) -> str:
    if not field_file or not getattr(field_file, 'name', ''):
        return ''
    rel = _ruta_segura_zip(field_file.name)
    try:
        fpath = Path(field_file.path)
    except Exception:
        return ''
    if fpath.is_file():
        archivos_media[rel] = fpath
        return rel
    return ''


def _serializar_paquete(
    *,
    empresas: tuple[str, ...] | list[str],
    propietarios: tuple[str, ...] | list[str],
    codigos_extra: tuple[str, ...] | list[str],
) -> tuple[dict[str, Any], dict[str, Path]]:
    from autenticacion.models import PerfilUsuario
    from ..models import (
        CampoFormato,
        Departamento,
        Empresa,
        Formato,
        Indicador,
        IndicadorDPR,
        Periodo,
        ReferenciaDocumento,
        SeccionFormato,
        SubArea,
        TipoDocumento,
        VersionDocumento,
    )

    docs = list(
        seleccionar_documentos_produccion(
            empresas=empresas,
            propietarios=propietarios,
            codigos_extra=codigos_extra,
        )
    )
    doc_ids = {d.id for d in docs}
    doc_codigos = {d.codigo for d in docs}

    # Propietarios estrictamente referenciados (sin contraseñas ni cuentas de prueba)
    stub_usernames = sorted({d.propietario.username for d in docs if d.propietario_id})
    stub_set = set(stub_usernames)
    usuarios_stub = []
    for u in User.objects.filter(username__in=stub_usernames).order_by('username'):
        perfil = PerfilUsuario.objects.filter(usuario=u).select_related('departamento').first()
        usuarios_stub.append({
            'username': u.username,
            'first_name': u.first_name or '',
            'last_name': u.last_name or '',
            'email': u.email or '',
            'is_staff': bool(u.is_staff),
            'is_superuser': bool(u.is_superuser),
            'rol': perfil.rol if perfil else 'trabajador',
            'departamento_codigo': (
                perfil.departamento.codigo if (perfil and perfil.departamento_id) else None
            ),
            'grupo_ldap': (perfil.grupo_ldap if perfil else ''),
            'cargo': (perfil.cargo if perfil else ''),
        })

    empresas_data = [
        {
            'codigo': e.codigo,
            'nombre': e.nombre,
            'color': e.color,
            'es_corporativo': bool(e.es_corporativo),
            'orden': e.orden,
            'activo': bool(e.activo),
        }
        for e in Empresa.objects.order_by('orden', 'codigo')
    ]

    deptos_data = [
        {
            'codigo': dep.codigo,
            'nombre': dep.nombre,
            'empresa_codigo': dep.empresa.codigo if dep.empresa_id else None,
            'jefe_username': (
                dep.jefe.username
                if (dep.jefe_id and dep.jefe.username in stub_set)
                else None
            ),
            'activo': bool(dep.activo),
        }
        for dep in Departamento.objects.select_related('empresa', 'jefe').order_by('codigo')
    ]

    subareas_data = [
        {
            'departamento_codigo': sa.departamento.codigo,
            'nombre': sa.nombre,
            'activo': bool(sa.activo),
        }
        for sa in SubArea.objects.select_related('departamento').order_by('departamento__codigo', 'nombre')
    ]

    periodos_data = [
        {
            'nombre': p.nombre,
            'meses': p.meses,
            'activo': bool(p.activo),
            'orden': p.orden,
        }
        for p in Periodo.objects.order_by('orden', 'meses')
    ]

    tipos_data = [
        {
            'key': t.key,
            'nombre': t.nombre,
            'codigo': t.codigo,
            'descripcion': t.descripcion,
            'activo': bool(t.activo),
            'periodo_vigencia_nombre': t.periodo_vigencia.nombre if t.periodo_vigencia_id else None,
            'periodo_retencion_nombre': t.periodo_retencion.nombre if t.periodo_retencion_id else None,
            'requiere_vigencia': bool(t.requiere_vigencia),
            'usa_departamentos_afectados': bool(t.usa_departamentos_afectados),
            'usa_responsables': bool(t.usa_responsables),
            'usa_participantes': bool(t.usa_participantes),
            'usa_documentos_relacionados': bool(t.usa_documentos_relacionados),
            'icono': t.icono,
            'color': t.color,
            'solo_jefes': bool(t.solo_jefes),
            'sin_prefijo_depto': bool(t.sin_prefijo_depto),
            'usa_prefijo_empresa': bool(t.usa_prefijo_empresa),
            'unico_por_empresa': bool(t.unico_por_empresa),
        }
        for t in TipoDocumento.objects.select_related('periodo_vigencia', 'periodo_retencion').order_by('key')
    ]

    archivos_media: dict[str, Path] = {}

    formatos_data = []
    secciones_por_fmt: dict[int, list[SeccionFormato]] = {}
    for sec in SeccionFormato.objects.order_by('formato_id', 'orden', 'id'):
        secciones_por_fmt.setdefault(sec.formato_id, []).append(sec)
    campos_por_sec: dict[int, list[CampoFormato]] = {}
    for cmp_obj in CampoFormato.objects.order_by('seccion_id', 'orden', 'id'):
        campos_por_sec.setdefault(cmp_obj.seccion_id, []).append(cmp_obj)

    for fmt in (
        Formato.objects
        .select_related('departamento', 'documento_procedimiento')
        .prefetch_related('departamentos_compartidos')
        .order_by('codigo')
    ):
        xlsx_rel = _registrar_media(archivos_media, fmt.plantilla_xlsx)
        pdf_rel = _registrar_media(archivos_media, fmt.plantilla_pdf)
        proc_cod = (
            fmt.documento_procedimiento.codigo
            if (fmt.documento_procedimiento_id and fmt.documento_procedimiento.codigo in doc_codigos)
            else None
        )
        secciones_list = []
        for sec in secciones_por_fmt.get(fmt.id, ()):
            secciones_list.append({
                'titulo': sec.titulo,
                'descripcion': sec.descripcion,
                'orden': sec.orden,
                'campos': [
                    {
                        'clave': c.clave,
                        'etiqueta': c.etiqueta,
                        'tipo': c.tipo,
                        'origen': c.origen,
                        'ayuda': c.ayuda,
                        'opciones': c.opciones,
                        'requerido': bool(c.requerido),
                        'ancho': c.ancho,
                        'orden': c.orden,
                        'celda_excel': c.celda_excel,
                        'config_tabla': c.config_tabla,
                        'incluir_etiqueta': bool(c.incluir_etiqueta),
                    }
                    for c in campos_por_sec.get(sec.id, ())
                ],
            })
        formatos_data.append({
            'codigo': fmt.codigo,
            'nombre': fmt.nombre,
            'version': fmt.version,
            'edicion': fmt.edicion,
            'fecha_vigencia': _date_iso(fmt.fecha_vigencia),
            'procedimiento': fmt.procedimiento,
            'instructivo_html': fmt.instructivo_html,
            'plantilla_xlsx': xlsx_rel,
            'plantilla_pdf': pdf_rel,
            'aplica_creacion': bool(fmt.aplica_creacion),
            'aplica_modificacion': bool(fmt.aplica_modificacion),
            'aplica_eliminacion': bool(fmt.aplica_eliminacion),
            'activo': bool(fmt.activo),
            'permite_registros': bool(fmt.permite_registros),
            'departamento_codigo': fmt.departamento.codigo if fmt.departamento_id else None,
            'visibilidad': fmt.visibilidad,
            'requiere_contexto_documento': bool(fmt.requiere_contexto_documento),
            'frecuencia': fmt.frecuencia,
            'modo_registro': fmt.modo_registro,
            'documento_procedimiento_codigo': proc_cod,
            'requiere_aprobacion': bool(fmt.requiere_aprobacion),
            'departamentos_compartidos_codigos': sorted(
                dep.codigo for dep in fmt.departamentos_compartidos.all()
            ),
            'secciones': secciones_list,
        })

    docs_data = []
    for d in docs:
        arch_rel = _registrar_media(archivos_media, d.archivo)
        arch_pdf_rel = _registrar_media(archivos_media, d.archivo_pdf)
        plant_orig = (
            d.plantilla_origen.codigo
            if (d.plantilla_origen_id and d.plantilla_origen.codigo in doc_codigos)
            else None
        )
        aprob_user = (
            d.aprobado_por.username
            if (d.aprobado_por_id and d.aprobado_por.username in stub_set)
            else None
        )
        docs_data.append({
            'uuid': str(d.uuid),
            'codigo': d.codigo,
            'tipo_key': d.tipo_id,
            'nombre': d.nombre,
            'descripcion': d.descripcion,
            'estado': d.estado,
            'version_actual': d.version_actual,
            'clasificacion': d.clasificacion,
            'es_plantilla': bool(d.es_plantilla),
            'plantilla_origen_codigo': plant_orig,
            'fecha_retencion': _date_iso(d.fecha_retencion),
            'fecha_destruccion': _date_iso(d.fecha_destruccion),
            'fecha_vencimiento': _date_iso(d.fecha_vencimiento),
            'aviso_vencimiento_enviado': bool(d.aviso_vencimiento_enviado),
            'hash_integridad': d.hash_integridad,
            'archivo': arch_rel,
            'archivo_pdf': arch_pdf_rel,
            'tipo_archivo': d.tipo_archivo,
            'propietario_username': d.propietario.username,
            'departamento_codigo': d.departamento.codigo if d.departamento_id else None,
            'empresa': d.empresa,
            'afecta_todos': bool(d.afecta_todos),
            'participantes': d.participantes,
            'revision': d.revision,
            'aprobado_por_username': aprob_user,
            'fecha_aprobacion': _dt_iso(d.fecha_aprobacion),
            'fecha_vigencia': _date_iso(d.fecha_vigencia),
            'proxima_revision': _date_iso(d.proxima_revision),
            'historial_cambios': d.historial_cambios,
            'periodo_vigencia_nombre': d.periodo_vigencia.nombre if d.periodo_vigencia_id else None,
            'periodo_retencion_nombre': d.periodo_retencion.nombre if d.periodo_retencion_id else None,
            'resumen_ia': d.resumen_ia,
            'resumen_ia_texto': d.resumen_ia_texto,
            'resumen_ia_estado': d.resumen_ia_estado,
            'resumen_ia_fecha': _dt_iso(d.resumen_ia_fecha),
            'resumen_ia_modelo': d.resumen_ia_modelo,
            'resumen_ia_version': d.resumen_ia_version,
            'resumen_ia_error': d.resumen_ia_error,
            'resumen_ia_solicitado': _dt_iso(d.resumen_ia_solicitado),
            'revision_edicion': d.revision_edicion,
            'organigrama_sha256': d.organigrama_sha256,
            'datos_dpr': d.datos_dpr,
            'documentos_relacionados_codigos': sorted(
                rel.codigo for rel in d.documentos_relacionados.all() if rel.codigo in doc_codigos
            ),
            'departamentos_afectados_codigos': sorted(
                dep.codigo for dep in d.departamentos_afectados.all()
            ),
            'responsables_codigos': sorted(
                dep.codigo for dep in d.responsables.all()
            ),
        })

    versiones_data = []
    for v in (
        VersionDocumento.objects
        .filter(documento_id__in=doc_ids)
        .select_related('documento', 'documento__propietario', 'creado_por')
        .order_by('documento__codigo', 'id')
    ):
        v_arch = _registrar_media(archivos_media, v.archivo)
        creador = (
            v.creado_por.username
            if (v.creado_por_id and v.creado_por.username in stub_set)
            else v.documento.propietario.username
        )
        versiones_data.append({
            'documento_codigo': v.documento.codigo,
            'numero_version': v.numero_version,
            'archivo': v_arch,
            'datos_organigrama': v.datos_organigrama,
            'datos_dpr': v.datos_dpr,
            'cambios': v.cambios,
            'creado_por_username': creador,
            'activa': bool(v.activa),
        })

    referencias_data = [
        {
            'documento_codigo': ref.documento.codigo,
            'codigo_destino': ref.codigo_destino,
            'creado_por_username': (
                ref.creado_por.username
                if (ref.creado_por_id and ref.creado_por.username in stub_set)
                else None
            ),
        }
        for ref in (
            ReferenciaDocumento.objects
            .filter(documento_id__in=doc_ids)
            .select_related('documento', 'creado_por')
            .order_by('documento__codigo', 'codigo_destino')
        )
    ]

    vinc_ind = list(
        IndicadorDPR.objects
        .filter(documento_id__in=doc_ids)
        .select_related('documento', 'indicador', 'indicador__departamento')
        .order_by('documento__codigo', 'orden', 'id')
    )
    ind_ids = {vi.indicador_id for vi in vinc_ind}

    indicadores_data = []
    for ind in (
        Indicador.objects
        .filter(id__in=ind_ids)
        .select_related('departamento', 'creado_por', 'responsable_usuario')
        .order_by('nombre', 'id')
    ):
        indicadores_data.append({
            'uuid': str(ind.uuid),
            'nombre': ind.nombre,
            'objetivo': ind.objetivo,
            'tipo_calculo': ind.tipo_calculo,
            'etiqueta_numerador': ind.etiqueta_numerador,
            'etiqueta_denominador': ind.etiqueta_denominador,
            'formula_texto': ind.formula_texto,
            'unidad': ind.unidad,
            'meta_operador': ind.meta_operador,
            'meta_valor': _dec_str(ind.meta_valor),
            'frecuencia': ind.frecuencia,
            'responsable_cargo': ind.responsable_cargo,
            'responsable_usuario_username': (
                ind.responsable_usuario.username
                if (ind.responsable_usuario_id and ind.responsable_usuario.username in stub_set)
                else None
            ),
            'departamento_codigo': ind.departamento.codigo if ind.departamento_id else None,
            'activo': bool(ind.activo),
            'creado_por_username': (
                ind.creado_por.username
                if (ind.creado_por_id and ind.creado_por.username in stub_set)
                else None
            ),
        })

    indicadores_dpr_data = [
        {
            'documento_codigo': vi.documento.codigo,
            'indicador_uuid': str(vi.indicador.uuid),
            'indicador_nombre': vi.indicador.nombre,
            'indicador_departamento_codigo': (
                vi.indicador.departamento.codigo if vi.indicador.departamento_id else None
            ),
            'orden': vi.orden,
            'frecuencia_override': vi.frecuencia_override,
            'responsable_override': vi.responsable_override,
            'meta_valor_override': _dec_str(vi.meta_valor_override),
        }
        for vi in vinc_ind
    ]

    meta = {
        'version': FORMATO_PAQUETE_VERSION,
        'exportado_en': timezone.now().isoformat(),
        'filtros': {
            'empresas': list(empresas),
            'propietarios': list(propietarios),
            'codigos_extra': list(codigos_extra),
        },
        'conteos': {
            'usuarios_stub': len(usuarios_stub),
            'empresas': len(empresas_data),
            'departamentos': len(deptos_data),
            'subareas': len(subareas_data),
            'periodos': len(periodos_data),
            'tipos_documento': len(tipos_data),
            'formatos': len(formatos_data),
            'documentos': len(docs_data),
            'versiones': len(versiones_data),
            'referencias': len(referencias_data),
            'indicadores': len(indicadores_data),
            'indicadores_dpr': len(indicadores_dpr_data),
            'archivos_media': len(archivos_media),
        },
    }

    paquete = {
        'meta': meta,
        'usuarios_stub': usuarios_stub,
        'empresas': empresas_data,
        'departamentos': deptos_data,
        'subareas': subareas_data,
        'periodos': periodos_data,
        'tipos_documento': tipos_data,
        'formatos': formatos_data,
        'documentos': docs_data,
        'versiones': versiones_data,
        'referencias': referencias_data,
        'indicadores': indicadores_data,
        'indicadores_dpr': indicadores_dpr_data,
    }
    return paquete, archivos_media


def exportar_paquete_zip(
    ruta_destino: str | os.PathLike,
    *,
    empresas: tuple[str, ...] | list[str] = ('FS',),
    propietarios: tuple[str, ...] | list[str] = ('acastellano',),
    codigos_extra: tuple[str, ...] | list[str] = CODIGOS_DOCUMENTOS_OFICIALES_EXTRA,
) -> dict[str, Any]:
    """Genera un archivo ``.zip`` portable con catálogos, documentos seleccionados y ``media/``."""
    destino = Path(ruta_destino)
    destino.parent.mkdir(parents=True, exist_ok=True)

    paquete, archivos_media = _serializar_paquete(
        empresas=empresas,
        propietarios=propietarios,
        codigos_extra=codigos_extra,
    )

    with zipfile.ZipFile(destino, 'w', compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            'manifest.json',
            json.dumps(paquete['meta'], ensure_ascii=False, indent=2),
        )
        zf.writestr(
            'datos.json',
            json.dumps(paquete, ensure_ascii=False, indent=2),
        )
        for rel, path_real in sorted(archivos_media.items()):
            zf.write(path_real, arcname=f'media/{rel}')

    resumen = dict(paquete['meta']['conteos'])
    resumen['archivo_zip'] = str(destino)
    resumen['tamano_bytes'] = destino.stat().st_size
    return resumen


def _recalcular_secuencias_documentos(documentos: list[Any]) -> int:
    from ..models import Documento, SecuenciaCodigo

    actualizadas = 0
    claves_vistas = set()
    for doc in documentos:
        if not doc.tipo_id:
            continue
        cfg = Documento._tipo_config(doc.tipo_id)
        clave = Documento._clave_secuencia(
            doc.departamento if doc.departamento_id else None,
            doc.tipo_id,
            bool(doc.es_plantilla),
            empresa=doc.empresa or '',
            cfg=cfg,
        )
        if clave in claves_vistas:
            continue
        claves_vistas.add(clave)
        max_num = Documento._max_secuencia(
            doc.departamento if doc.departamento_id else None,
            doc.tipo_id,
            bool(doc.es_plantilla),
            empresa=doc.empresa or '',
            cfg=cfg,
        )
        seq = SecuenciaCodigo.objects.filter(clave=clave).first()
        if seq is None:
            SecuenciaCodigo.objects.create(clave=clave, ultimo=max_num)
            actualizadas += 1
        elif seq.ultimo < max_num:
            seq.ultimo = max_num
            seq.save(update_fields=['ultimo', 'actualizado_en'])
            actualizadas += 1
    return actualizadas


def _activar_piloto_post_importacion() -> None:
    from .configuracion_acceso import (
        PRESET_PILOTO_JEFATURAS,
        guardar_configuracion_acceso,
    )
    from .configuracion_ia import (
        guardar_configuracion_ia,
        obtener_configuracion_ia,
    )

    guardar_configuracion_acceso(PRESET_PILOTO_JEFATURAS, usuario=None)
    cfg_ia = obtener_configuracion_ia(usar_cache=False)
    guardar_configuracion_ia(
        {
            'ia_habilitada': True,
            'resumen_habilitado': True,
            'asesor_dpr_habilitado': True,
            'asesor_contexto_habilitado': True,
            'briefing_direccion_habilitado': True,
            'chat_asesor_habilitado': True,
            'modelo_principal': cfg_ia.modelo_principal,
            'modelo_fallback': cfg_ia.modelo_fallback,
            'modelo_avanzado': cfg_ia.modelo_avanzado,
            'temperatura': cfg_ia.temperatura,
            'max_tokens': cfg_ia.max_tokens,
            'reintentos': cfg_ia.reintentos,
            'max_mb_archivo': cfg_ia.max_mb_archivo,
            'cuota_trabajador': 10,
            'cuota_coordinador': 15,
            'cuota_jefe': 20,
            'cuota_estrategico': 60,
            'cuota_administrador': 0,
            'tope_global_diario': max(cfg_ia.tope_global_diario or 0, 250),
            'roles_chat_permitidos': ['administrador', 'jefe_departamento'],
            'permitir_confidencial': cfg_ia.permitir_confidencial,
            'contexto_institucional': cfg_ia.contexto_institucional,
        },
        usuario=None,
    )


def _resolver_indicador_para_import(ind_data: dict[str, Any], depto):
    from ..models import Indicador

    uid = ind_data.get('uuid')
    if uid:
        existente = Indicador.objects.filter(uuid=uid).first()
        if existente is not None:
            return existente

    nombre = ind_data.get('nombre') or ''
    if depto is not None:
        candidatos = list(Indicador.objects.filter(departamento=depto, nombre__iexact=nombre))
    else:
        candidatos = list(Indicador.objects.filter(departamento__isnull=True, nombre__iexact=nombre))
    if not candidatos:
        return None

    tiene_formula = any(
        k in ind_data
        for k in (
            'tipo_calculo',
            'etiqueta_numerador',
            'etiqueta_denominador',
            'formula_texto',
            'config_formula',
        )
    )
    if not tiene_formula:
        return candidatos[0] if len(candidatos) == 1 else None

    hash_obj = Indicador.calcular_formula_hash(
        ind_data.get('tipo_calculo'),
        ind_data.get('etiqueta_numerador'),
        ind_data.get('etiqueta_denominador'),
        ind_data.get('formula_texto'),
        config_formula=ind_data.get('config_formula'),
    )
    for cand in candidatos:
        cand_hash = cand.formula_hash or Indicador.calcular_formula_hash(
            cand.tipo_calculo,
            cand.etiqueta_numerador,
            cand.etiqueta_denominador,
            cand.formula_texto,
            config_formula=cand.config_formula,
        )
        if cand_hash == hash_obj:
            return cand
    return None


def importar_paquete_zip(
    ruta_zip: str | os.PathLike,
    *,
    dry_run: bool = False,
    activar_piloto: bool = True,
) -> dict[str, Any]:
    """Importa un paquete ``.zip`` de forma idempotente y segura sin contraseñas."""
    origen = Path(ruta_zip)
    if not origen.is_file():
        raise FileNotFoundError(f'No existe el paquete: {origen}')

    with zipfile.ZipFile(origen, 'r') as zf:
        if 'datos.json' not in zf.namelist():
            raise ValueError('El paquete ZIP no contiene datos.json.')
        paquete = json.loads(zf.read('datos.json').decode('utf-8'))

        meta = paquete.get('meta') or {}
        if meta.get('version') != FORMATO_PAQUETE_VERSION:
            raise ValueError(f'Versión de paquete no soportada: {meta.get("version")!r}')

        media_entries: list[tuple[str, str]] = []
        for member in zf.namelist():
            if not member.startswith('media/') or member.endswith('/'):
                continue
            rel = _ruta_segura_zip(member[len('media/'):])
            media_entries.append((member, rel))

        if dry_run:
            return {
                'dry_run': True,
                'meta': meta,
                'conteos': dict(meta.get('conteos') or {}),
                'archivos_media_zip': len(media_entries),
                'activar_piloto': activar_piloto,
            }

        from autenticacion.models import PerfilUsuario
        from ..cache_utils import (
            invalidar_departamentos,
            invalidar_empresas,
            invalidar_menu_global,
            invalidar_periodos,
            invalidar_tipos,
        )
        from ..models import (
            CampoFormato,
            Departamento,
            Documento,
            Empresa,
            Formato,
            Indicador,
            IndicadorDPR,
            Periodo,
            ReferenciaDocumento,
            SeccionFormato,
            SubArea,
            TipoDocumento,
            VersionDocumento,
        )

        media_root = Path(settings.MEDIA_ROOT).resolve()
        media_root.mkdir(parents=True, exist_ok=True)
        archivos_escritos = 0

        with transaction.atomic():
            # 1. Extraer archivos media/ validando ZipSlip
            for member, rel in media_entries:
                destino_archivo = (media_root / rel).resolve()
                if media_root not in destino_archivo.parents and destino_archivo != media_root:
                    raise ValueError(f'Path traversal detectado: {member}')
                destino_archivo.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(member, 'r') as src, open(destino_archivo, 'wb') as dst:
                    dst.write(src.read())
                archivos_escritos += 1

            # 2. Catálogos base
            empresas_map: dict[str, Empresa] = {}
            for item in paquete.get('empresas') or []:
                emp, _ = Empresa.objects.update_or_create(
                    codigo=item['codigo'],
                    defaults={
                        'nombre': item['nombre'],
                        'color': item.get('color') or '#0284C7',
                        'es_corporativo': bool(item.get('es_corporativo')),
                        'orden': int(item.get('orden') or 0),
                        'activo': bool(item.get('activo', True)),
                    },
                )
                empresas_map[emp.codigo] = emp

            periodos_map: dict[str, Periodo] = {}
            for item in paquete.get('periodos') or []:
                per, _ = Periodo.objects.update_or_create(
                    nombre=item['nombre'],
                    defaults={
                        'meses': int(item['meses']),
                        'activo': bool(item.get('activo', True)),
                        'orden': int(item.get('orden') or 0),
                    },
                )
                periodos_map[per.nombre] = per

            tipos_map: dict[str, TipoDocumento] = {}
            for item in paquete.get('tipos_documento') or []:
                td, _ = TipoDocumento.objects.update_or_create(
                    key=item['key'],
                    defaults={
                        'nombre': item['nombre'],
                        'codigo': item['codigo'],
                        'descripcion': item.get('descripcion') or '',
                        'activo': bool(item.get('activo', True)),
                        'periodo_vigencia': periodos_map.get(item.get('periodo_vigencia_nombre')),
                        'periodo_retencion': periodos_map.get(item.get('periodo_retencion_nombre')),
                        'requiere_vigencia': bool(item.get('requiere_vigencia', True)),
                        'usa_departamentos_afectados': bool(item.get('usa_departamentos_afectados', True)),
                        'usa_responsables': bool(item.get('usa_responsables', True)),
                        'usa_participantes': bool(item.get('usa_participantes', True)),
                        'usa_documentos_relacionados': bool(item.get('usa_documentos_relacionados', True)),
                        'icono': item.get('icono') or 'file-lines',
                        'color': item.get('color') or 'primary',
                        'solo_jefes': bool(item.get('solo_jefes', False)),
                        'sin_prefijo_depto': bool(item.get('sin_prefijo_depto', False)),
                        'usa_prefijo_empresa': bool(item.get('usa_prefijo_empresa', False)),
                        'unico_por_empresa': bool(item.get('unico_por_empresa', False)),
                    },
                )
                tipos_map[td.key] = td

            deptos_map: dict[str, Departamento] = {}
            for item in paquete.get('departamentos') or []:
                dep, _ = Departamento.objects.update_or_create(
                    codigo=item['codigo'],
                    defaults={
                        'nombre': item['nombre'],
                        'empresa': empresas_map.get(item.get('empresa_codigo')),
                        'activo': bool(item.get('activo', True)),
                    },
                )
                deptos_map[dep.codigo] = dep

            for item in paquete.get('subareas') or []:
                dep = deptos_map.get(item.get('departamento_codigo'))
                if dep is None:
                    continue
                SubArea.objects.update_or_create(
                    departamento=dep,
                    nombre=item['nombre'],
                    defaults={'activo': bool(item.get('activo', True))},
                )

            # 3. Cuentas stub AD-only (sin contraseñas locales)
            users_map: dict[str, User] = {}
            for item in paquete.get('usuarios_stub') or []:
                uname = item['username']
                user, created = User.objects.get_or_create(
                    username=uname,
                    defaults={
                        'first_name': item.get('first_name') or '',
                        'last_name': item.get('last_name') or '',
                        'email': item.get('email') or '',
                        'is_staff': bool(item.get('is_staff', False)),
                        'is_superuser': bool(item.get('is_superuser', False)),
                        'is_active': True,
                    },
                )
                if created:
                    user.set_unusable_password()
                    user.save(update_fields=['password'])

                dep_user = deptos_map.get(item.get('departamento_codigo'))
                PerfilUsuario.objects.get_or_create(
                    usuario=user,
                    defaults={
                        'rol': item.get('rol') or 'trabajador',
                        'departamento': dep_user,
                        'grupo_ldap': item.get('grupo_ldap') or '',
                        'cargo': item.get('cargo') or '',
                    },
                )
                users_map[uname] = user

            # Asignar jefes solo cuando existen en stub o ya existían en BD
            for item in paquete.get('departamentos') or []:
                jefe_uname = item.get('jefe_username')
                if not jefe_uname:
                    continue
                jefe_obj = users_map.get(jefe_uname) or User.objects.filter(username=jefe_uname).first()
                dep = deptos_map.get(item['codigo'])
                if dep is not None and jefe_obj is not None and dep.jefe_id != jefe_obj.id:
                    dep.jefe = jefe_obj
                    dep.save(update_fields=['jefe'])

            # 4. Formatos dinámicos + Secciones + Campos
            formatos_map: dict[str, Formato] = {}
            for item in paquete.get('formatos') or []:
                fmt, _ = Formato.objects.update_or_create(
                    codigo=item['codigo'],
                    defaults={
                        'nombre': item['nombre'],
                        'version': item.get('version') or '1',
                        'edicion': item.get('edicion') or '1',
                        'fecha_vigencia': _parse_date_opt(item.get('fecha_vigencia')),
                        'procedimiento': item.get('procedimiento') or '',
                        'instructivo_html': item.get('instructivo_html') or '',
                        'plantilla_xlsx': item.get('plantilla_xlsx') or '',
                        'plantilla_pdf': item.get('plantilla_pdf') or '',
                        'aplica_creacion': bool(item.get('aplica_creacion', True)),
                        'aplica_modificacion': bool(item.get('aplica_modificacion', True)),
                        'aplica_eliminacion': bool(item.get('aplica_eliminacion', True)),
                        'activo': bool(item.get('activo', True)),
                        'permite_registros': bool(item.get('permite_registros', False)),
                        'departamento': deptos_map.get(item.get('departamento_codigo')),
                        'visibilidad': item.get('visibilidad') or 'solo_departamento',
                        'requiere_contexto_documento': bool(item.get('requiere_contexto_documento', True)),
                        'frecuencia': item.get('frecuencia') or 'eventual',
                        'modo_registro': item.get('modo_registro') or 'digital',
                        'requiere_aprobacion': bool(item.get('requiere_aprobacion', True)),
                    },
                )
                comp_deps = [
                    deptos_map[c] for c in (item.get('departamentos_compartidos_codigos') or [])
                    if c in deptos_map
                ]
                fmt.departamentos_compartidos.set(comp_deps)

                for sec_item in item.get('secciones') or []:
                    sec = SeccionFormato.objects.filter(
                        formato=fmt,
                        orden=int(sec_item.get('orden') or 0),
                    ).first()
                    if sec is None:
                        sec = SeccionFormato.objects.create(
                            formato=fmt,
                            titulo=sec_item['titulo'],
                            descripcion=sec_item.get('descripcion') or '',
                            orden=int(sec_item.get('orden') or 0),
                        )
                    else:
                        sec.titulo = sec_item['titulo']
                        sec.descripcion = sec_item.get('descripcion') or ''
                        sec.save(update_fields=['titulo', 'descripcion'])

                    for c_item in sec_item.get('campos') or []:
                        CampoFormato.objects.update_or_create(
                            seccion=sec,
                            clave=c_item['clave'],
                            defaults={
                                'etiqueta': c_item['etiqueta'],
                                'tipo': c_item['tipo'],
                                'origen': c_item.get('origen') or 'usuario',
                                'ayuda': c_item.get('ayuda') or '',
                                'opciones': c_item.get('opciones') or [],
                                'requerido': bool(c_item.get('requerido', False)),
                                'ancho': c_item.get('ancho') or 'full',
                                'orden': int(c_item.get('orden') or 0),
                                'celda_excel': c_item.get('celda_excel') or '',
                                'config_tabla': c_item.get('config_tabla') or {},
                                'incluir_etiqueta': bool(c_item.get('incluir_etiqueta', False)),
                            },
                        )
                formatos_map[fmt.codigo] = fmt

            # 5. Documentos — Pasada 1 (registros base sin FK recursiva/M2M)
            docs_map: dict[str, Documento] = {}
            for item in paquete.get('documentos') or []:
                prop = users_map.get(item['propietario_username']) or User.objects.get(
                    username=item['propietario_username'],
                )
                aprob = (
                    users_map.get(item.get('aprobado_por_username'))
                    if item.get('aprobado_por_username')
                    else None
                )
                defaults_doc = {
                    'uuid': item['uuid'],
                    'tipo': tipos_map.get(item.get('tipo_key')),
                    'nombre': item['nombre'],
                    'descripcion': item.get('descripcion') or '',
                    'estado': item['estado'],
                    'version_actual': item.get('version_actual') or '1',
                    'clasificacion': item.get('clasificacion') or 'interno',
                    'es_plantilla': bool(item.get('es_plantilla', False)),
                    'fecha_retencion': _parse_date_opt(item.get('fecha_retencion')),
                    'fecha_destruccion': _parse_date_opt(item.get('fecha_destruccion')),
                    'fecha_vencimiento': _parse_date_opt(item.get('fecha_vencimiento')),
                    'aviso_vencimiento_enviado': bool(item.get('aviso_vencimiento_enviado', False)),
                    'hash_integridad': item.get('hash_integridad') or '',
                    'archivo': item.get('archivo') or '',
                    'archivo_pdf': item.get('archivo_pdf') or '',
                    'tipo_archivo': item.get('tipo_archivo') or '',
                    'propietario': prop,
                    'departamento': deptos_map.get(item.get('departamento_codigo')),
                    'empresa': item.get('empresa') or '',
                    'afecta_todos': bool(item.get('afecta_todos', False)),
                    'participantes': item.get('participantes') or [],
                    'revision': int(item.get('revision') or 1),
                    'aprobado_por': aprob,
                    'fecha_aprobacion': _parse_dt_opt(item.get('fecha_aprobacion')),
                    'fecha_vigencia': _parse_date_opt(item.get('fecha_vigencia')),
                    'proxima_revision': _parse_date_opt(item.get('proxima_revision')),
                    'historial_cambios': item.get('historial_cambios') or [],
                    'periodo_vigencia': periodos_map.get(item.get('periodo_vigencia_nombre')),
                    'periodo_retencion': periodos_map.get(item.get('periodo_retencion_nombre')),
                    'resumen_ia': item.get('resumen_ia'),
                    'resumen_ia_texto': item.get('resumen_ia_texto') or '',
                    'resumen_ia_estado': item.get('resumen_ia_estado') or 'pendiente',
                    'resumen_ia_fecha': _parse_dt_opt(item.get('resumen_ia_fecha')),
                    'resumen_ia_modelo': item.get('resumen_ia_modelo') or '',
                    'resumen_ia_version': item.get('resumen_ia_version') or '',
                    'resumen_ia_error': item.get('resumen_ia_error') or '',
                    'resumen_ia_solicitado': _parse_dt_opt(item.get('resumen_ia_solicitado')),
                    'revision_edicion': int(item.get('revision_edicion') or 0),
                    'organigrama_sha256': item.get('organigrama_sha256') or '',
                    'datos_dpr': item.get('datos_dpr') or {},
                }
                doc_obj, _ = Documento.objects.update_or_create(
                    codigo=item['codigo'],
                    defaults=defaults_doc,
                )
                docs_map[doc_obj.codigo] = doc_obj

            # 6. Pasada 2: plantilla_origen, M2M y Formato.documento_procedimiento
            for item in paquete.get('documentos') or []:
                doc_obj = docs_map[item['codigo']]
                plant_cod = item.get('plantilla_origen_codigo')
                if plant_cod and plant_cod in docs_map and doc_obj.plantilla_origen_id != docs_map[plant_cod].id:
                    doc_obj.plantilla_origen = docs_map[plant_cod]
                    doc_obj.save(update_fields=['plantilla_origen'])
                doc_obj.documentos_relacionados.set([
                    docs_map[c] for c in (item.get('documentos_relacionados_codigos') or [])
                    if c in docs_map
                ])
                doc_obj.departamentos_afectados.set([
                    deptos_map[c] for c in (item.get('departamentos_afectados_codigos') or [])
                    if c in deptos_map
                ])
                doc_obj.responsables.set([
                    deptos_map[c] for c in (item.get('responsables_codigos') or [])
                    if c in deptos_map
                ])

            for item in paquete.get('formatos') or []:
                proc_cod = item.get('documento_procedimiento_codigo')
                if proc_cod and proc_cod in docs_map:
                    fmt = formatos_map[item['codigo']]
                    if fmt.documento_procedimiento_id != docs_map[proc_cod].id:
                        fmt.documento_procedimiento = docs_map[proc_cod]
                        fmt.save(update_fields=['documento_procedimiento'])

            # 7. Versiones, Referencias e Indicadores
            versiones_count = 0
            for v_item in paquete.get('versiones') or []:
                doc_obj = docs_map.get(v_item['documento_codigo'])
                if doc_obj is None:
                    continue
                creador = users_map.get(v_item['creado_por_username']) or doc_obj.propietario
                VersionDocumento.objects.update_or_create(
                    documento=doc_obj,
                    numero_version=v_item['numero_version'],
                    defaults={
                        'archivo': v_item.get('archivo') or '',
                        'datos_organigrama': v_item.get('datos_organigrama'),
                        'datos_dpr': v_item.get('datos_dpr'),
                        'cambios': v_item.get('cambios') or '',
                        'creado_por': creador,
                        'activa': bool(v_item.get('activa', False)),
                    },
                )
                versiones_count += 1

            referencias_count = 0
            for r_item in paquete.get('referencias') or []:
                doc_obj = docs_map.get(r_item['documento_codigo'])
                if doc_obj is None:
                    continue
                cod_dest = (r_item.get('codigo_destino') or '').strip()[:255]
                if not cod_dest:
                    continue
                dest_obj = (
                    docs_map.get(cod_dest)
                    or Documento.objects.filter(codigo__iexact=cod_dest).first()
                )
                creador = (
                    users_map.get(r_item.get('creado_por_username'))
                    if r_item.get('creado_por_username')
                    else None
                ) or doc_obj.creado_por
                ReferenciaDocumento.objects.update_or_create(
                    documento=doc_obj,
                    codigo_destino=cod_dest,
                    defaults={
                        'documento_destino': dest_obj,
                        'creado_por': creador,
                    },
                )
                referencias_count += 1

            indicadores_map: dict[str, Indicador] = {}
            for ind_item in paquete.get('indicadores') or []:
                dep = deptos_map.get(ind_item.get('departamento_codigo'))
                existente = _resolver_indicador_para_import(ind_item, dep)
                creador = (
                    users_map.get(ind_item.get('creado_por_username'))
                    if ind_item.get('creado_por_username')
                    else None
                )
                resp_u = (
                    users_map.get(ind_item.get('responsable_usuario_username'))
                    if ind_item.get('responsable_usuario_username')
                    else None
                )
                vals = {
                    'nombre': ind_item['nombre'],
                    'objetivo': ind_item.get('objetivo') or '',
                    'tipo_calculo': ind_item.get('tipo_calculo') or 'porcentaje',
                    'etiqueta_numerador': ind_item.get('etiqueta_numerador') or '',
                    'etiqueta_denominador': ind_item.get('etiqueta_denominador') or '',
                    'formula_texto': ind_item.get('formula_texto') or '',
                    'unidad': ind_item.get('unidad') or '%',
                    'meta_operador': ind_item.get('meta_operador') or 'gte',
                    'meta_valor': _parse_dec_opt(ind_item.get('meta_valor')),
                    'frecuencia': ind_item.get('frecuencia') or 'mensual',
                    'responsable_cargo': ind_item.get('responsable_cargo') or '',
                    'responsable_usuario': resp_u,
                    'departamento': dep,
                    'activo': bool(ind_item.get('activo', True)),
                    'creado_por': creador,
                }
                if existente is None:
                    ind_obj = Indicador.objects.create(uuid=ind_item['uuid'], **vals)
                else:
                    for k, v in vals.items():
                        setattr(existente, k, v)
                    existente.save()
                    ind_obj = existente
                indicadores_map[str(ind_item['uuid'])] = ind_obj

            ind_dpr_count = 0
            for vi_item in paquete.get('indicadores_dpr') or []:
                doc_obj = docs_map.get(vi_item['documento_codigo'])
                ind_obj = indicadores_map.get(str(vi_item['indicador_uuid']))
                if doc_obj is None or ind_obj is None:
                    continue
                IndicadorDPR.objects.update_or_create(
                    documento=doc_obj,
                    indicador=ind_obj,
                    defaults={
                        'orden': int(vi_item.get('orden') or 0),
                        'frecuencia_override': vi_item.get('frecuencia_override') or '',
                        'responsable_override': vi_item.get('responsable_override') or '',
                        'meta_valor_override': _parse_dec_opt(vi_item.get('meta_valor_override')),
                    },
                )
                ind_dpr_count += 1

            secuencias_actualizadas = _recalcular_secuencias_documentos(list(docs_map.values()))

            if activar_piloto:
                _activar_piloto_post_importacion()

        invalidar_tipos()
        invalidar_periodos()
        invalidar_departamentos()
        invalidar_empresas()
        invalidar_menu_global()

        return {
            'dry_run': False,
            'empresas': len(empresas_map),
            'departamentos': len(deptos_map),
            'periodos': len(periodos_map),
            'tipos_documento': len(tipos_map),
            'usuarios_stub': len(users_map),
            'formatos': len(formatos_map),
            'documentos': len(docs_map),
            'versiones': versiones_count,
            'referencias': referencias_count,
            'indicadores': len(indicadores_map),
            'indicadores_dpr': ind_dpr_count,
            'archivos_media': archivos_escritos,
            'secuencias_actualizadas': secuencias_actualizadas,
            'activar_piloto': activar_piloto,
        }
