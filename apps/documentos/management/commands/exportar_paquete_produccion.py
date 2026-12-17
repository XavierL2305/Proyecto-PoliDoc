"""Exporta catálogos, documentos seleccionados y media a un .zip portable para producción."""
from __future__ import annotations

from django.core.management.base import BaseCommand

from documentos.services.migracion_paquete import (
    CODIGOS_DOCUMENTOS_OFICIALES_EXTRA,
    exportar_paquete_zip,
)


def _split_csv(raw: str) -> tuple[str, ...]:
    return tuple(x.strip() for x in (raw or '').split(',') if x.strip())


class Command(BaseCommand):
    help = (
        'Exporta un paquete .zip portable con catálogos base, formatos, '
        'documentos de FS, documentos de acastellano, organigrama y mapa de procesos.'
    )

    def add_arguments(self, parser):
        parser.add_argument(
            '--output',
            default='/app/data/paquete_produccion_polidoc.zip',
            help='Ruta del archivo .zip de salida.',
        )
        parser.add_argument(
            '--empresas',
            default='FS',
            help='Códigos de empresa separados por coma (default: FS).',
        )
        parser.add_argument(
            '--propietarios',
            default='acastellano',
            help='Usernames propietarios a incluir separados por coma (default: acastellano).',
        )
        parser.add_argument(
            '--codigos-extra',
            default=','.join(CODIGOS_DOCUMENTOS_OFICIALES_EXTRA),
            help='Códigos exactos adicionales a incluir (separados por coma).',
        )

    def handle(self, *args, **options):
        resumen = exportar_paquete_zip(
            options['output'],
            empresas=_split_csv(options['empresas']),
            propietarios=_split_csv(options['propietarios']),
            codigos_extra=_split_csv(options['codigos_extra']),
        )
        tam_mb = resumen['tamano_bytes'] / (1024 * 1024)
        self.stdout.write(
            self.style.SUCCESS(
                f"Paquete generado: {resumen['archivo_zip']} ({tam_mb:.2f} MB)\n"
                f"  Empresas={resumen['empresas']} | Deptos={resumen['departamentos']} | "
                f"Tipos={resumen['tipos_documento']} | Formatos={resumen['formatos']}\n"
                f"  Documentos={resumen['documentos']} | Versiones={resumen['versiones']} | "
                f"Referencias={resumen['referencias']}\n"
                f"  Indicadores={resumen['indicadores']} | IndicadorDPR={resumen['indicadores_dpr']}\n"
                f"  Usuarios stub AD={resumen['usuarios_stub']} | Archivos media={resumen['archivos_media']}"
            ),
        )
