"""Comando idempotente para digitalizar formularios oficiales (Fase 4)."""
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models.functions import Upper

from documentos.models import Formato
from documentos.services.formatos_digitales import (
    DEFINICIONES_DIGITALES,
    aplicar_estructura_digital,
)


def _seleccionar_codigos(solo_raw, lote_opt):
    catalogo = list(DEFINICIONES_DIGITALES.keys())
    if solo_raw:
        tokens = [t.strip() for t in solo_raw.split(',') if t.strip()]
        mapa_upper = {c.upper(): c for c in catalogo}
        desconocidos = [t for t in tokens if t.upper() not in mapa_upper]
        if desconocidos:
            raise CommandError(
                f'Códigos desconocidos en --solo: {", ".join(desconocidos)}. '
                f'Disponibles: {", ".join(catalogo)}.',
            )
        objetivos = []
        vistos = set()
        for t in tokens:
            cod = mapa_upper[t.upper()]
            if cod not in vistos:
                vistos.add(cod)
                objetivos.append(cod)
        catalogo = objetivos

    if lote_opt is not None:
        lotes_validos = sorted({
            d['lote'] for d in DEFINICIONES_DIGITALES.values()
        })
        if lote_opt not in lotes_validos:
            raise CommandError(
                f'Lote no válido ({lote_opt}). Disponibles: {", ".join(str(x) for x in lotes_validos)}.',
            )
        catalogo = [
            c for c in catalogo if DEFINICIONES_DIGITALES[c]['lote'] == lote_opt
        ]

    if not catalogo:
        raise CommandError('No hay formularios seleccionados para digitalizar.')
    return catalogo


class Command(BaseCommand):
    help = (
        'Activa los formularios oficiales digitalizados (Fase 4) creando su '
        'estructura web interactiva y cambiando modo_registro (hibrido por defecto).'
    )

    def add_arguments(self, parser):
        parser.add_argument(
            '--solo',
            type=str,
            default='',
            help='Códigos separados por coma (ej. SNd-FOR-001,FS-FOR-032).',
        )
        parser.add_argument(
            '--lote',
            type=int,
            default=None,
            help='Filtra por número de lote (2 o 3).',
        )
        parser.add_argument(
            '--modo',
            type=str,
            choices=('hibrido', 'digital'),
            default='hibrido',
            help='Modo destino de registro (hibrido por defecto).',
        )
        parser.add_argument(
            '--forzar-estructura',
            action='store_true',
            help='Recrea secciones y campos existentes (pisa cambios del Constructor).',
        )
        parser.add_argument(
            '--dry-run',
            action='store_true',
            help='Valida catálogo y formatos existentes en BD sin escribir cambios.',
        )

    def handle(self, *args, **options):
        codigos = _seleccionar_codigos(
            options.get('solo') or '',
            options.get('lote'),
        )
        modo = options.get('modo') or 'hibrido'
        forzar_estructura = bool(options.get('forzar_estructura'))
        dry_run = bool(options.get('dry_run'))

        codigos_upper = [c.upper() for c in codigos]
        formatos_qs = (
            Formato.objects.annotate(codigo_upper=Upper('codigo'))
            .filter(codigo_upper__in=codigos_upper, activo=True)
            .prefetch_related('secciones')
        )
        por_codigo = {f.codigo.upper(): f for f in formatos_qs}

        faltantes = [c for c in codigos if c.upper() not in por_codigo]
        if faltantes:
            raise CommandError(
                f'Faltan formatos activos en BD: {", ".join(faltantes)}. '
                'Ejecuta cargar_formatos_oficiales primero.',
            )

        sin_plantilla = []
        for c in codigos:
            archivo = getattr(por_codigo[c.upper()], 'plantilla_xlsx', None)
            nombre = getattr(archivo, 'name', '') if archivo else ''
            try:
                existe = bool(nombre and archivo.storage.exists(nombre))
            except (OSError, ValueError):
                existe = False
            if not existe:
                sin_plantilla.append(c)
        if sin_plantilla:
            raise CommandError(
                f'Los siguientes formatos no tienen plantilla XLSX cargada en disco: {", ".join(sin_plantilla)}.',
            )

        if dry_run:
            con_estructura = sum(
                1 for c in codigos if len(por_codigo[c.upper()].secciones.all()) > 0
            )
            por_crear = len(codigos) - con_estructura
            extra_forzar = ' [forzar_estructura]' if forzar_estructura else ''
            self.stdout.write(
                self.style.SUCCESS(
                    f'[DRY-RUN] {len(codigos)} formatos listos para modo={modo}{extra_forzar} '
                    f'(crear_estructura={por_crear}, con_estructura={con_estructura}).'
                )
            )
            return

        digitalizados = 0
        conservados = 0
        omitidos = 0
        with transaction.atomic():
            for cod in codigos:
                fmt = por_codigo[cod.upper()]
                resultado = aplicar_estructura_digital(
                    fmt,
                    DEFINICIONES_DIGITALES[cod],
                    forzar_estructura=forzar_estructura,
                    modo=modo,
                )
                if resultado == 'digitalizado':
                    digitalizados += 1
                elif resultado == 'conservado':
                    conservados += 1
                else:
                    omitidos += 1

        self.stdout.write(
            self.style.SUCCESS(
                f'Digitalización ({modo}): {digitalizados} digitalizados, '
                f'{conservados} conservados (solo modo), {omitidos} omitidos.'
            )
        )
