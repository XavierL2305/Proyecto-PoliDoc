"""Comando idempotente para dar de alta los 38 formularios XLSX oficiales (Fase 3)."""
from datetime import date
import hashlib
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from documentos.models import Departamento, Formato
from documentos.services import for_006
from documentos.services.formatos_oficiales import (
    FORMATOS_OFICIALES,
    resolver_ruta_xlsx,
)
from documentos.services.referencias import buscar_documentos_por_codigos
from documentos.validators import validar_archivo_documento

XLSX_MIME = (
    'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
)


def _resolver_fuente_dir(fuente_opt):
    if fuente_opt:
        ruta = Path(fuente_opt)
        if not ruta.is_dir():
            raise CommandError(f'El directorio --fuente no existe: "{ruta}".')
        return ruta

    base = Path(settings.BASE_DIR)
    for candidata in (base / 'documentacion', base.parent / 'documentacion'):
        if candidata.is_dir():
            return candidata
    raise CommandError(
        'No se encontró la carpeta documentacion/; especifica --fuente <ruta>.',
    )


def _seleccionar_items(solo_raw, depto_raw):
    items = list(FORMATOS_OFICIALES)
    if solo_raw:
        tokens = [t.strip() for t in solo_raw.split(',') if t.strip()]
        catalogo_upper = {x['codigo'].upper(): x for x in items}
        desconocidos = [t for t in tokens if t.upper() not in catalogo_upper]
        if desconocidos:
            raise CommandError(
                f'Códigos desconocidos en --solo: {", ".join(desconocidos)}.',
            )
        objetivos = {t.upper() for t in tokens}
        items = [x for x in items if x['codigo'].upper() in objetivos]

    if depto_raw:
        objetivo_depto = depto_raw.strip().upper()
        deptos_validos = {x['departamento_codigo'].upper() for x in FORMATOS_OFICIALES}
        if objetivo_depto not in deptos_validos:
            raise CommandError(
                f'Departamento no soportado en --departamento: "{depto_raw}". '
                f'Disponibles: {", ".join(sorted(deptos_validos))}.',
            )
        items = [
            x for x in items
            if x['departamento_codigo'].upper() == objetivo_depto
        ]

    if not items:
        raise CommandError('No hay formularios seleccionados para cargar.')
    return items


def _fecha(iso_str):
    return date.fromisoformat(iso_str) if iso_str else None


def _sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def _sha256_field(field_file):
    if not field_file or not getattr(field_file, 'name', ''):
        return ''
    try:
        if not field_file.storage.exists(field_file.name):
            return ''
        with field_file.open('rb') as fh:
            return hashlib.sha256(fh.read()).hexdigest()
    except (OSError, ValueError):
        return ''


def _programar_borrado_plantilla(storage, campo, nombre_anterior):
    """Borra ``nombre_anterior`` post-commit si ningún otro ``Formato`` lo usa."""
    if not nombre_anterior:
        return

    def _limpiar():
        filtro = {campo: nombre_anterior}
        if not Formato.objects.filter(**filtro).exists():
            try:
                storage.delete(nombre_anterior)
            except (OSError, ValueError):
                pass

    transaction.on_commit(_limpiar)


def _prevalidar(items, fuente_dir):
    deptos_req = set()
    docs_req = set()
    for x in items:
        deptos_req.add(x['departamento_codigo'].upper())
        for dc in x['departamentos_compartidos']:
            deptos_req.add(dc.upper())
        if x['documento_procedimiento_codigo']:
            docs_req.add(x['documento_procedimiento_codigo'])

    deptos = {d.codigo.upper(): d for d in Departamento.objects.filter(activo=True)}
    faltantes_deptos = sorted(deptos_req - set(deptos.keys()))
    if faltantes_deptos:
        raise CommandError(
            f'Faltan departamentos activos: {", ".join(faltantes_deptos)}.',
        )

    docs_map = buscar_documentos_por_codigos(docs_req, solo_activos=True)
    faltantes_docs = sorted(
        c for c in docs_req if c.upper() not in docs_map
    )
    if faltantes_docs:
        raise CommandError(
            f'Faltan procedimientos/DPR activos: {", ".join(faltantes_docs)}. '
            f'Ejecuta cargar_dprs_oficiales y cargar_procedimientos_oficiales primero.',
        )

    preparados = []
    for x in items:
        ruta = resolver_ruta_xlsx(fuente_dir, x)
        if ruta is None:
            raise CommandError(
                f'No se encontró el XLSX fuente para {x["codigo"]} '
                f'(esperado en "{x["archivo_relativo"]}").',
            )
        xlsx_bytes = ruta.read_bytes()
        nombre_upload = f'{x["codigo"]}.xlsx'
        try:
            validar_archivo_documento(
                SimpleUploadedFile(
                    nombre_upload, xlsx_bytes, content_type=XLSX_MIME,
                ),
            )
        except ValidationError as exc:
            raise CommandError(
                f'Validación de archivo fallida en {x["codigo"]}: {exc}',
            ) from exc

        doc_proc_cod = x['documento_procedimiento_codigo']
        preparados.append({
            'item': x,
            'ruta': ruta,
            'xlsx_bytes': xlsx_bytes,
            'sha256': _sha256_bytes(xlsx_bytes),
            'departamento': deptos[x['departamento_codigo'].upper()],
            'compartidos': [
                deptos[dc.upper()] for dc in x['departamentos_compartidos']
            ],
            'documento_procedimiento': (
                docs_map[doc_proc_cod.upper()] if doc_proc_cod else None
            ),
        })
    return preparados


class Command(BaseCommand):
    help = (
        'Carga de forma idempotente los 38 formularios XLSX oficiales '
        '(FS-FOR-001..033 y SNd-FOR-001..005) en modo archivo.'
    )

    def add_arguments(self, parser):
        parser.add_argument(
            '--fuente',
            type=str,
            default='',
            help='Carpeta raíz con los XLSX oficiales (por defecto documentacion/).',
        )
        parser.add_argument(
            '--solo',
            type=str,
            default='',
            help='Códigos separados por coma (ej. FS-FOR-012,SNd-FOR-001).',
        )
        parser.add_argument(
            '--departamento',
            type=str,
            default='',
            help='Filtra la carga por departamento dueño (FS o SNd).',
        )
        parser.add_argument(
            '--forzar',
            action='store_true',
            help='Actualiza metadatos/vínculos y reemplaza XLSX solo si cambió SHA-256.',
        )
        parser.add_argument(
            '--dry-run',
            action='store_true',
            help='Pre-valida catálogo y archivos sin escribir en BD ni disco.',
        )

    def handle(self, *args, **options):
        fuente_dir = _resolver_fuente_dir((options.get('fuente') or '').strip())
        items = _seleccionar_items(
            options.get('solo') or '',
            options.get('departamento') or '',
        )
        preparados = _prevalidar(items, fuente_dir)
        forzar = bool(options.get('forzar'))

        if options.get('dry_run'):
            creables = 0
            existentes = 0
            con_proc = sum(
                1 for p in preparados if p['documento_procedimiento'] is not None
            )
            for p in preparados:
                cod = p['item']['codigo']
                if Formato.objects.filter(codigo__iexact=cod).exists():
                    existentes += 1
                else:
                    creables += 1
            self.stdout.write(
                self.style.SUCCESS(
                    f'[DRY-RUN] {len(preparados)} formularios válidos '
                    f'(crear={creables}, existentes={existentes}, '
                    f'con_procedimiento={con_proc}).'
                )
            )
            return

        creados = 0
        actualizados = 0
        omitidos = 0

        for prep in preparados:
            item = prep['item']
            codigo = item['codigo']
            existente = Formato.objects.filter(codigo__iexact=codigo).first()
            if existente is not None and not forzar:
                omitidos += 1
                continue

            fecha_vig = _fecha(item['fecha_vigencia'])
            with transaction.atomic():
                if existente is None:
                    fmt = Formato(
                        codigo=codigo,
                        nombre=item['nombre'],
                        version=item['version'],
                        edicion=item['edicion'],
                        fecha_vigencia=fecha_vig,
                        procedimiento=item['procedimiento'],
                        documento_procedimiento=prep['documento_procedimiento'],
                        departamento=prep['departamento'],
                        visibilidad=item['visibilidad'],
                        modo_registro=item['modo_registro'],
                        permite_registros=item['permite_registros'],
                        requiere_aprobacion=item['requiere_aprobacion'],
                        frecuencia=item['frecuencia'],
                        requiere_contexto_documento=item['requiere_contexto_documento'],
                        aplica_creacion=item['aplica_creacion'],
                        aplica_modificacion=item['aplica_modificacion'],
                        aplica_eliminacion=item['aplica_eliminacion'],
                        activo=True,
                    )
                    fmt._omitir_lista_maestra = True
                    fmt.plantilla_xlsx.save(
                        f'{codigo}.xlsx',
                        ContentFile(prep['xlsx_bytes']),
                        save=False,
                    )
                    fmt.save()
                    creados += 1
                else:
                    fmt = existente
                    old_xlsx = fmt.plantilla_xlsx.name if fmt.plantilla_xlsx else ''
                    old_pdf = fmt.plantilla_pdf.name if fmt.plantilla_pdf else ''
                    sha_actual = _sha256_field(fmt.plantilla_xlsx)
                    xlsx_cambio = sha_actual != prep['sha256']
                    esta_digitalizado = (
                        fmt.modo_registro in ('hibrido', 'digital')
                        or fmt.secciones.exists()
                    )

                    fmt.codigo = codigo
                    fmt.nombre = item['nombre']
                    fmt.version = item['version']
                    fmt.edicion = item['edicion']
                    fmt.fecha_vigencia = fecha_vig
                    fmt.procedimiento = item['procedimiento']
                    fmt.documento_procedimiento = prep['documento_procedimiento']
                    fmt.departamento = prep['departamento']
                    fmt.visibilidad = item['visibilidad']
                    if not esta_digitalizado:
                        fmt.modo_registro = item['modo_registro']
                    fmt.permite_registros = item['permite_registros']
                    fmt.requiere_aprobacion = item['requiere_aprobacion']
                    fmt.frecuencia = item['frecuencia']
                    fmt.requiere_contexto_documento = item['requiere_contexto_documento']
                    fmt.aplica_creacion = item['aplica_creacion']
                    fmt.aplica_modificacion = item['aplica_modificacion']
                    fmt.aplica_eliminacion = item['aplica_eliminacion']
                    fmt.activo = True
                    fmt._omitir_lista_maestra = True
                    fmt._omitir_preview_pdf = True

                    if xlsx_cambio:
                        fmt.plantilla_xlsx.save(
                            f'{codigo}.xlsx',
                            ContentFile(prep['xlsx_bytes']),
                            save=False,
                        )
                    if old_pdf and (fmt.modo_registro == 'archivo' or xlsx_cambio):
                        storage_pdf = fmt.plantilla_pdf.storage
                        fmt.plantilla_pdf = ''
                        _programar_borrado_plantilla(
                            storage_pdf, 'plantilla_pdf', old_pdf,
                        )
                    fmt.save()
                    if xlsx_cambio and old_xlsx and old_xlsx != fmt.plantilla_xlsx.name:
                        _programar_borrado_plantilla(
                            fmt.plantilla_xlsx.storage, 'plantilla_xlsx', old_xlsx,
                        )
                    actualizados += 1

                fmt.departamentos_compartidos.set(prep['compartidos'])

        if (creados + actualizados) > 0 and for_006.formato_for_006() is not None:
            reg_maestra = for_006.registro_lista_maestra(crear=True)
            for_006.sincronizar(registro=reg_maestra, modo='combinar')

        self.stdout.write(
            self.style.SUCCESS(
                f'Formularios: {creados} creados, {actualizados} actualizados, '
                f'{omitidos} omitidos.'
            )
        )
