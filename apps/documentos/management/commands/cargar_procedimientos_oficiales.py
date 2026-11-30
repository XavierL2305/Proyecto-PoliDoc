"""Comando idempotente para cargar los 21 procedimientos PDF oficiales (Fase 2)."""
from datetime import datetime
import hashlib
from pathlib import Path

from django.conf import settings
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from documentos.models import (
    Departamento,
    Documento,
    ReferenciaDocumento,
    SecuenciaCodigo,
    TipoDocumento,
    VersionDocumento,
)
from documentos.services.for_004 import filtrar_relaciones_bloqueadas
from documentos.services.procedimientos_oficiales import (
    PROCEDIMIENTOS_OFICIALES,
    resolver_ruta_pdf,
)
from documentos.services.referencias import (
    asegurar_referencia_pendiente,
    buscar_documento_por_codigo,
    documento_es_accesible_para_referencia,
)
from documentos.signals import resolver_referencias
from documentos.validators import validar_archivo_documento


def _resolver_usuario(username):
    if username:
        usuario = User.objects.filter(username=username).first()
        if usuario is None:
            raise CommandError(f'No existe el usuario "{username}".')
        return usuario
    admin = (
        User.objects
        .filter(is_active=True, perfil__rol='administrador')
        .order_by('id')
        .first()
    )
    if admin is not None:
        return admin
    superu = User.objects.filter(is_active=True, is_superuser=True).order_by('id').first()
    if superu is not None:
        return superu
    raise CommandError('No hay usuario administrador/superusuario activo; pasa --usuario.')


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


def _seleccionar_items(solo_raw, sin_sgc):
    items = list(PROCEDIMIENTOS_OFICIALES)
    if solo_raw:
        tokens = [t.strip() for t in solo_raw.split(',') if t.strip()]
        catalogo_por_upper = {x['codigo'].upper(): x for x in items}
        desconocidos = [t for t in tokens if t.upper() not in catalogo_por_upper]
        if desconocidos:
            raise CommandError(
                f'Códigos desconocidos en --solo: {", ".join(desconocidos)}.',
            )
        objetivos = {t.upper() for t in tokens}
        items = [x for x in items if x['codigo'].upper() in objetivos]

    if sin_sgc:
        items = [x for x in items if x['codigo'].upper() != 'SGC-PRG-001']

    if not items:
        raise CommandError('No hay procedimientos seleccionados para cargar.')
    return items


def _fecha_aware(iso_str):
    dt = datetime.strptime(iso_str, '%Y-%m-%d').replace(hour=8, minute=0, second=0)
    return timezone.make_aware(dt, timezone.get_current_timezone())


def _sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def _sha256_archivo_actual(doc):
    archivo = getattr(doc, 'archivo', None)
    if not archivo or not getattr(archivo, 'name', ''):
        return ''
    try:
        if not archivo.storage.exists(archivo.name):
            return ''
        with archivo.open('rb') as fh:
            return hashlib.sha256(fh.read()).hexdigest()
    except (OSError, ValueError):
        return ''


def _programar_borrado_si_huerfano(storage, nombre_anterior):
    """Borra ``nombre_anterior`` post-commit solo si nadie lo sigue referenciando."""
    if not nombre_anterior:
        return

    def _limpiar():
        en_uso = (
            Documento.objects.filter(archivo=nombre_anterior).exists()
            or VersionDocumento.objects.filter(archivo=nombre_anterior).exists()
        )
        if not en_uso:
            try:
                storage.delete(nombre_anterior)
            except (OSError, ValueError):
                pass

    transaction.on_commit(_limpiar)


def _prevalidar(items, fuente_dir):
    tipos_req = {x['tipo_key'] for x in items}
    tipos = {
        t.key: t
        for t in TipoDocumento.objects.filter(key__in=tipos_req, activo=True)
    }
    faltantes_tipos = sorted(tipos_req - set(tipos.keys()))
    if faltantes_tipos:
        raise CommandError(
            f'Faltan tipos de documento activos: {", ".join(faltantes_tipos)}. '
            f'Ejecuta poblar_tipos_documento primero.',
        )

    deptos_req = set()
    for x in items:
        deptos_req.add(x['departamento_codigo'].upper())
        for af in x['departamentos_afectados']:
            deptos_req.add(af.upper())

    deptos = {
        d.codigo.upper(): d
        for d in Departamento.objects.filter(activo=True)
    }
    faltantes_deptos = sorted(deptos_req - set(deptos.keys()))
    if faltantes_deptos:
        raise CommandError(
            f'Faltan departamentos activos: {", ".join(faltantes_deptos)}.',
        )

    preparados = []
    for x in items:
        ruta = resolver_ruta_pdf(fuente_dir, x)
        if ruta is None:
            raise CommandError(
                f'No se encontró el PDF fuente para {x["codigo"]} '
                f'(esperado en "{x["archivo_relativo"]}").',
            )
        pdf_bytes = ruta.read_bytes()
        nombre_upload = f'{x["codigo"]}.pdf'
        try:
            validar_archivo_documento(
                SimpleUploadedFile(
                    nombre_upload, pdf_bytes, content_type='application/pdf',
                ),
            )
        except ValidationError as exc:
            raise CommandError(
                f'Validación de archivo fallida en {x["codigo"]}: {exc}',
            ) from exc

        preparados.append({
            'item': x,
            'ruta': ruta,
            'pdf_bytes': pdf_bytes,
            'sha256': _sha256_bytes(pdf_bytes),
            'tipo': tipos[x['tipo_key']],
            'departamento': deptos[x['departamento_codigo'].upper()],
            'departamentos_afectados': [
                deptos[c.upper()] for c in x['departamentos_afectados']
            ],
        })
    return preparados


def _sincronizar_secuencias(pares_depto_tipo):
    for depto, tipo_obj in sorted(
        pares_depto_tipo, key=lambda pair: (pair[0].codigo, pair[1].key),
    ):
        clave = Documento._clave_secuencia(depto, tipo_obj.key, False)
        max_doc = Documento._max_secuencia(depto, tipo_obj.key, False)
        with transaction.atomic():
            seq, created = SecuenciaCodigo.objects.select_for_update().get_or_create(
                clave=clave, defaults={'ultimo': max_doc},
            )
            if not created and seq.ultimo < max_doc:
                seq.ultimo = max_doc
                seq.save(update_fields=['ultimo', 'actualizado_en'])


class Command(BaseCommand):
    help = (
        'Carga de forma idempotente los 21 procedimientos PDF oficiales '
        '(SGC-PRG-001, FAC-PRE-004, FS-PRE-001..015 y SNd-PRE-001..004).'
    )

    def add_arguments(self, parser):
        parser.add_argument(
            '--fuente',
            type=str,
            default='',
            help='Carpeta raíz con los PDFs oficiales (por defecto documentacion/).',
        )
        parser.add_argument(
            '--solo',
            type=str,
            default='',
            help='Códigos separados por coma (ej. FS-PRE-001,SNd-PRE-001).',
        )
        parser.add_argument(
            '--sin-sgc',
            action='store_true',
            help='Omite la carga de SGC-PRG-001.',
        )
        parser.add_argument(
            '--usuario',
            type=str,
            default='',
            help='Username propietario/aprobador para los documentos cargados.',
        )
        parser.add_argument(
            '--forzar',
            action='store_true',
            help='Actualiza metadatos/relaciones y reemplaza archivo solo si cambió SHA-256.',
        )
        parser.add_argument(
            '--dry-run',
            action='store_true',
            help='Pre-valida archivos y catálogo sin escribir en BD ni almacenamiento.',
        )

    def handle(self, *args, **options):
        fuente_dir = _resolver_fuente_dir((options.get('fuente') or '').strip())
        items = _seleccionar_items(
            options.get('solo') or '', bool(options.get('sin_sgc')),
        )
        preparados = _prevalidar(items, fuente_dir)
        forzar = bool(options.get('forzar'))

        if options.get('dry_run'):
            creables = 0
            existentes = 0
            refs_pend = 0
            for p in preparados:
                cod = p['item']['codigo']
                if buscar_documento_por_codigo(cod) is None:
                    creables += 1
                else:
                    existentes += 1
                refs_pend += ReferenciaDocumento.objects.filter(
                    codigo_destino__iexact=cod, documento_destino__isnull=True,
                ).count()
            self.stdout.write(
                self.style.SUCCESS(
                    f'[DRY-RUN] {len(preparados)} procedimientos válidos '
                    f'(crear={creables}, existentes={existentes}, '
                    f'refs_pendientes_resolubles={refs_pend}).'
                )
            )
            return

        usuario = _resolver_usuario((options.get('usuario') or '').strip())
        creados = 0
        actualizados = 0
        omitidos = 0
        procesados_para_refs = []
        pares_secuencia = set()

        # Pasada 1: crear/actualizar Documento, archivo, VersionDocumento y refs entrantes.
        for prep in preparados:
            item = prep['item']
            codigo = item['codigo']
            depto = prep['departamento']
            tipo_obj = prep['tipo']
            pares_secuencia.add((depto, tipo_obj))

            existente = buscar_documento_por_codigo(codigo)
            if existente is not None and not forzar:
                omitidos += 1
                continue

            fecha_vig = _fecha_aware(item['fecha_vigencia'])
            with transaction.atomic():
                if existente is None:
                    doc = Documento(
                        tipo=tipo_obj,
                        nombre=item['nombre'],
                        codigo=codigo,
                        descripcion=item['descripcion'],
                        empresa=item['empresa'],
                        departamento=depto,
                        clasificacion=item['clasificacion'],
                        estado='activo',
                        es_plantilla=False,
                        tipo_archivo='pdf',
                        archivo_pdf='',
                        version_actual=item['version'],
                        revision=item['revision'],
                        propietario=usuario,
                        aprobado_por=usuario,
                        fecha_aprobacion=fecha_vig,
                        fecha_vigencia=fecha_vig,
                        fecha_vencimiento=None,
                        proxima_revision=None,
                        periodo_vigencia=None,
                        afecta_todos=bool(item['afecta_todos']),
                        historial_cambios=(
                            f'v{item["version"]} - Carga oficial ({codigo})'
                        ),
                    )
                    doc.archivo.save(
                        f'{codigo}.pdf', ContentFile(prep['pdf_bytes']), save=False,
                    )
                    doc.save()
                    creados += 1
                else:
                    doc = existente
                    old_name = doc.archivo.name if doc.archivo else ''
                    sha_actual = _sha256_archivo_actual(doc)
                    archivo_cambio = sha_actual != prep['sha256']

                    doc.tipo = tipo_obj
                    doc.nombre = item['nombre']
                    doc.descripcion = item['descripcion']
                    doc.empresa = item['empresa']
                    doc.departamento = depto
                    doc.clasificacion = item['clasificacion']
                    doc.estado = 'activo'
                    doc.es_plantilla = False
                    doc.tipo_archivo = 'pdf'
                    doc.archivo_pdf = ''
                    doc.version_actual = item['version']
                    doc.revision = item['revision']
                    doc.afecta_todos = bool(item['afecta_todos'])
                    doc.fecha_vigencia = fecha_vig
                    doc.fecha_vencimiento = None
                    if not doc.aprobado_por_id:
                        doc.aprobado_por = usuario
                        doc.fecha_aprobacion = fecha_vig

                    if archivo_cambio:
                        doc.archivo.save(
                            f'{codigo}.pdf',
                            ContentFile(prep['pdf_bytes']),
                            save=False,
                        )
                    doc.save()
                    if archivo_cambio and old_name and old_name != doc.archivo.name:
                        _programar_borrado_si_huerfano(
                            doc.archivo.storage, old_name,
                        )
                    actualizados += 1

                if doc.afecta_todos:
                    doc.departamentos_afectados.clear()
                else:
                    doc.departamentos_afectados.set(prep['departamentos_afectados'])

                version_obj = VersionDocumento.objects.filter(
                    documento=doc,
                    numero_version=doc.version_actual,
                ).first()
                archivo_nombre = doc.archivo.name if doc.archivo else ''
                if version_obj is None:
                    VersionDocumento.objects.create(
                        documento=doc,
                        numero_version=doc.version_actual,
                        archivo=archivo_nombre,
                        cambios=f'Carga inicial oficial ({codigo})',
                        creado_por=usuario,
                        activa=True,
                    )
                else:
                    campos_upd = []
                    actual_v = version_obj.archivo.name if version_obj.archivo else ''
                    if actual_v != archivo_nombre:
                        version_obj.archivo = archivo_nombre
                        campos_upd.append('archivo')
                    if not version_obj.activa:
                        version_obj.activa = True
                        campos_upd.append('activa')
                    if campos_upd:
                        version_obj.save(update_fields=campos_upd)

                # Se llama explícitamente después de fijar departamentos_afectados
                # para que referencias cross-depto (ej. FS -> FAC) se resuelvan.
                resolver_referencias(doc)

            procesados_para_refs.append((doc, item))

        # Pasada 2: referencias salientes entre Documentos cargados o futuros.
        for doc, item in procesados_para_refs:
            cod_refs = item.get('referencias_documentos') or ()
            if not cod_refs:
                continue
            with transaction.atomic():
                for cod_ref in cod_refs:
                    destino = buscar_documento_por_codigo(
                        cod_ref, solo_activos=True,
                    )
                    if destino is not None and documento_es_accesible_para_referencia(
                        destino, doc.departamento_id,
                    ):
                        permitidos = filtrar_relaciones_bloqueadas(doc, [destino])
                        if permitidos:
                            doc.documentos_relacionados.add(*permitidos)
                    elif destino is None:
                        asegurar_referencia_pendiente(
                            doc, cod_ref, creado_por=usuario,
                        )

        _sincronizar_secuencias(pares_secuencia)

        self.stdout.write(
            self.style.SUCCESS(
                f'Procedimientos: {creados} creados, {actualizados} actualizados, '
                f'{omitidos} omitidos.'
            )
        )
