"""Comando idempotente para cargar los DPRs oficiales (SGC-FOR-017) e indicadores."""
from datetime import datetime

from django.contrib.auth.models import User
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from documentos.models import (
    Departamento,
    Documento,
    Indicador,
    ReferenciaDocumento,
    TipoDocumento,
    VersionDocumento,
)
from documentos.services import for_006
from documentos.services.dpr import (
    TIPO_DPR,
    guardar_pdf_dpr,
    sincronizar_indicadores_dpr,
)
from documentos.services.dprs_oficiales import (
    DPRS_OFICIALES_POR_EMPRESA,
    construir_dprs_oficiales,
)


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


def _resolver_departamento(codigo_opt, empresa):
    codigo_buscado = (codigo_opt or empresa or '').strip()
    if codigo_buscado:
        depto = Departamento.objects.filter(codigo__iexact=codigo_buscado, activo=True).first()
        if depto is not None:
            return depto
        if codigo_opt:
            raise CommandError(f'No existe departamento activo con código "{codigo_opt}".')
    sgc = Departamento.objects.filter(codigo__iexact='SGC', activo=True).first()
    if sgc is not None:
        return sgc
    primero = Departamento.objects.filter(activo=True).order_by('id').first()
    if primero is not None:
        return primero
    raise CommandError('No hay departamentos activos en la base de datos.')


def _fecha_aware(iso_str):
    dt = datetime.strptime(iso_str, '%Y-%m-%d').replace(hour=8, minute=0, second=0)
    return timezone.make_aware(dt, timezone.get_current_timezone())


class Command(BaseCommand):
    help = 'Pobla de forma idempotente los DPRs oficiales (SGC-FOR-017) e indicadores de gestión.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--empresa',
            type=str,
            default='FS',
            help=f'Código de empresa ({", ".join(sorted(DPRS_OFICIALES_POR_EMPRESA))}).',
        )
        parser.add_argument(
            '--usuario',
            type=str,
            default='',
            help='Username propietario/aprobador registrado en la carga inicial.',
        )
        parser.add_argument(
            '--departamento',
            type=str,
            default='',
            help='Código de departamento dueño (por defecto igual a --empresa, fallback SGC).',
        )
        parser.add_argument(
            '--forzar',
            action='store_true',
            help='Actualiza contenido, indicadores y PDF de DPRs ya existentes.',
        )
        parser.add_argument(
            '--dry-run',
            action='store_true',
            help='Valida definiciones, flujogramas e indicadores sin escribir en BD.',
        )

    def handle(self, *args, **options):
        empresa = (options.get('empresa') or '').strip().upper()
        if empresa not in DPRS_OFICIALES_POR_EMPRESA:
            disponibles = ', '.join(sorted(DPRS_OFICIALES_POR_EMPRESA))
            raise CommandError(
                f'Empresa no soportada: "{empresa}". Disponibles: {disponibles}.'
            )

        items = construir_dprs_oficiales(empresa)
        total_nodos = sum(len(x['datos_dpr']['flujograma']['nodes']) for x in items)
        total_edges = sum(len(x['datos_dpr']['flujograma']['edges']) for x in items)
        total_inds = sum(len(x['indicadores']) for x in items)

        if options['dry_run']:
            self.stdout.write(
                self.style.SUCCESS(
                    f'[DRY-RUN] {len(items)} DPRs {empresa} válidos: '
                    f'{total_nodos} nodos, {total_edges} aristas, {total_inds} indicadores.'
                )
            )
            return

        tipo_obj = TipoDocumento.objects.filter(key=TIPO_DPR, activo=True).first()
        if tipo_obj is None:
            raise CommandError(
                'Falta TipoDocumento "descripcion_procesos". Ejecuta poblar_tipos_documento primero.'
            )

        usuario = _resolver_usuario((options.get('usuario') or '').strip())
        depto = _resolver_departamento((options.get('departamento') or '').strip(), empresa)
        forzar = bool(options['forzar'])

        creados = 0
        actualizados = 0
        omitidos = 0
        inds_creados = 0
        inds_reutilizados = 0
        docs_for_006 = []

        for item in items:
            codigo = item['codigo']
            doc_existente = Documento.objects.filter(codigo=codigo).first()
            if doc_existente is not None and not forzar:
                omitidos += 1
                continue

            with transaction.atomic():
                # 1. Crear o reutilizar indicadores del catálogo por nombre único
                vinc_list = []
                for idx, spec in enumerate(item['indicadores']):
                    ind = Indicador.objects.filter(nombre__iexact=spec['nombre']).first()
                    if ind is None:
                        ind = Indicador.objects.create(
                            nombre=spec['nombre'],
                            objetivo=spec['objetivo'],
                            tipo_calculo=spec['tipo_calculo'],
                            etiqueta_numerador=spec['etiqueta_numerador'],
                            etiqueta_denominador=spec['etiqueta_denominador'],
                            unidad=spec.get('unidad', '%'),
                            frecuencia=spec['frecuencia'],
                            responsable_cargo=spec['responsable_cargo'],
                            departamento=depto,
                            activo=True,
                            creado_por=usuario,
                        )
                        inds_creados += 1
                    else:
                        if forzar:
                            ind.objetivo = spec['objetivo']
                            ind.tipo_calculo = spec['tipo_calculo']
                            ind.etiqueta_numerador = spec['etiqueta_numerador']
                            ind.etiqueta_denominador = spec['etiqueta_denominador']
                            ind.unidad = spec.get('unidad', '%')
                            ind.frecuencia = spec['frecuencia']
                            ind.responsable_cargo = spec['responsable_cargo']
                            ind.save()
                        inds_reutilizados += 1
                    vinc_list.append({
                        'indicador_id': ind.id,
                        'orden': idx,
                        'frecuencia_override': '',
                        'responsable_override': '',
                        'meta_valor_override': None,
                    })

                datos_dpr = dict(item['datos_dpr'])
                datos_dpr['indicadores_vinc'] = vinc_list
                fecha_vig = _fecha_aware(item['fecha_vigencia'])

                if doc_existente is None:
                    doc = Documento.objects.create(
                        tipo=tipo_obj,
                        nombre=item['nombre'],
                        codigo=codigo,
                        descripcion=item['descripcion'],
                        empresa=empresa,
                        departamento=depto,
                        clasificacion='publico',
                        estado='activo',
                        version_actual='1',
                        revision='1',
                        propietario=usuario,
                        aprobado_por=usuario,
                        fecha_aprobacion=fecha_vig,
                        fecha_vigencia=fecha_vig,
                        afecta_todos=bool(item.get('afecta_todos', False)),
                        datos_dpr=datos_dpr,
                        historial_cambios=f'v1 - Carga oficial SGC-FOR-017 ({codigo})',
                    )
                    creados += 1
                else:
                    doc = doc_existente
                    doc.tipo = tipo_obj
                    doc.nombre = item['nombre']
                    doc.descripcion = item['descripcion']
                    doc.empresa = empresa
                    doc.departamento = depto
                    doc.clasificacion = 'publico'
                    doc.estado = 'activo'
                    doc.afecta_todos = bool(item.get('afecta_todos', False))
                    doc.datos_dpr = datos_dpr
                    if not doc.fecha_vigencia:
                        doc.fecha_vigencia = fecha_vig
                    if not doc.aprobado_por_id:
                        doc.aprobado_por = usuario
                        doc.fecha_aprobacion = fecha_vig
                    doc.save()
                    actualizados += 1

                if not doc.afecta_todos:
                    doc.departamentos_afectados.set([depto])
                else:
                    doc.departamentos_afectados.clear()

                sincronizar_indicadores_dpr(doc, vinc_list)

                # Referencias a otros documentos SGC (enlazado o pendiente si aún no existe)
                from documentos.services.referencias import (
                    asegurar_referencia_pendiente,
                    buscar_documento_por_codigo,
                )

                for cod_ref in item.get('referencias_sgc') or []:
                    cod_norm = str(cod_ref).strip()
                    if not cod_norm or cod_norm.upper() == doc.codigo.upper():
                        continue
                    destino = buscar_documento_por_codigo(
                        cod_norm, solo_activos=True,
                    )
                    if destino is not None:
                        doc.documentos_relacionados.add(destino)
                    else:
                        asegurar_referencia_pendiente(
                            doc, cod_norm, creado_por=usuario,
                        )

                version_obj = VersionDocumento.objects.filter(
                    documento=doc, numero_version=doc.version_actual, activa=True,
                ).first()
                if version_obj is None:
                    version_obj = VersionDocumento.objects.create(
                        documento=doc,
                        numero_version=doc.version_actual or '1',
                        archivo=None,
                        datos_dpr=datos_dpr,
                        cambios=f'Carga inicial oficial SGC-FOR-017 ({codigo})',
                        creado_por=usuario,
                        activa=True,
                    )

                guardar_pdf_dpr(doc, datos_dpr, version_obj=version_obj)
                docs_for_006.append(doc)

        if docs_for_006 and for_006.formato_for_006() is not None:
            for doc in docs_for_006:
                for_006.upsert_documento(doc)

        self.stdout.write(
            self.style.SUCCESS(
                f'DPRs {empresa}: {creados} creados, {actualizados} actualizados, {omitidos} omitidos | '
                f'Indicadores: {inds_creados} creados, {inds_reutilizados} reutilizados.'
            )
        )
