import hashlib
import json

import django.db.models.functions.text
from django.db import migrations, models


def poblar_formula_hash(apps, schema_editor):
    Indicador = apps.get_model('documentos', 'Indicador')
    lote = []
    for ind in Indicador.objects.all().iterator(chunk_size=500):
        firma = (
            (ind.tipo_calculo or '').strip().lower(),
            ' '.join((ind.etiqueta_numerador or '').strip().lower().split()),
            ' '.join((ind.etiqueta_denominador or '').strip().lower().split()),
            ' '.join((ind.formula_texto or '').strip().lower().split()),
        )
        ind.formula_hash = hashlib.sha256(
            json.dumps(firma, ensure_ascii=False).encode('utf-8'),
        ).hexdigest()
        lote.append(ind)
        if len(lote) >= 500:
            Indicador.objects.bulk_update(lote, ['formula_hash'])
            lote.clear()
    if lote:
        Indicador.objects.bulk_update(lote, ['formula_hash'])


class Migration(migrations.Migration):

    dependencies = [
        ('documentos', '0090_indicadores_resultados_for018_matriz62'),
    ]

    operations = [
        migrations.AddField(
            model_name='indicador',
            name='formula_hash',
            field=models.CharField(
                blank=True,
                db_index=True,
                default='',
                editable=False,
                max_length=64,
                verbose_name='Hash de fórmula',
            ),
        ),
        migrations.RunPython(poblar_formula_hash, migrations.RunPython.noop),
        migrations.RemoveConstraint(
            model_name='indicador',
            name='uniq_indicador_nombre_depto_ci',
        ),
        migrations.RemoveConstraint(
            model_name='indicador',
            name='uniq_indicador_nombre_global_ci',
        ),
        migrations.AddConstraint(
            model_name='indicador',
            constraint=models.UniqueConstraint(
                django.db.models.functions.text.Lower('nombre'),
                models.F('departamento'),
                models.F('formula_hash'),
                condition=models.Q(('departamento__isnull', False)),
                name='uniq_indicador_nombre_depto_formula_ci',
            ),
        ),
        migrations.AddConstraint(
            model_name='indicador',
            constraint=models.UniqueConstraint(
                django.db.models.functions.text.Lower('nombre'),
                models.F('formula_hash'),
                condition=models.Q(('departamento__isnull', True)),
                name='uniq_indicador_nombre_global_formula_ci',
            ),
        ),
    ]
