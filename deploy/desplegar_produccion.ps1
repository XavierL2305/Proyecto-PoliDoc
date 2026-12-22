<#
.SYNOPSIS
  Despliegue seguro y automático de POLIDOC con aviso global de mantenimiento.

.DESCRIPTION
  1) Muestra usuarios conectados/ausentes/editando.
  2) Ejecuta git pull --ff-only (salvo -SinPull).
  3) Construye las imágenes Docker con la app aún en línea (salvo -SinBuild).
  4) Solo si la compilación terminó bien, activa el aviso de mantenimiento,
     espera la cuenta regresiva, cambia el banner a 'danger', hace el relevo
     rápido con 'docker compose up -d --no-deps', espera el healthcheck y
     apaga el aviso automáticamente (incluso si abortas con Ctrl+C).
#>
[CmdletBinding()]
param(
    [ValidateRange(0, 230)]
    [int]$MinutosAviso = 5,
    [string]$Mensaje = '',
    [switch]$SinPull,
    [switch]$SinBuild,
    [switch]$SoloVerificar,
    [string]$ContenedorWeb = 'polidoc_web',
    [int]$TimeoutHealthSeg = 90
)

$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent $PSScriptRoot
$avisoActivado = $false
$tieneComandoAviso = $false
$relevoIniciado = $false
$listo = $false

function Write-Paso([string]$Texto) {
    Write-Host ""
    Write-Host "==> $Texto" -ForegroundColor Cyan
}

Push-Location $repoRoot
try {
    Write-Paso "Estado actual de presencia y mantenimiento ($ContenedorWeb)"
    try {
        docker exec $ContenedorWeb python manage.py aviso_mantenimiento estado
        if ($LASTEXITCODE -eq 0) {
            $tieneComandoAviso = $true
        } else {
            Write-Warning "No se pudo consultar el estado en $ContenedorWeb (código $LASTEXITCODE)."
        }
    } catch {
        Write-Warning "No se pudo ejecutar docker exec contra $ContenedorWeb."
    }

    if ($SoloVerificar) {
        Write-Host "Modo -SoloVerificar completado sin cambios." -ForegroundColor Green
        exit 0
    }

    if (-not $SinPull) {
        Write-Paso "Actualizando código fuente (git pull --ff-only)"
        git pull --ff-only
        if ($LASTEXITCODE -ne 0) {
            throw "git pull --ff-only falló (código $LASTEXITCODE). No se activó el aviso de mantenimiento."
        }
    }

    if (-not $SinBuild) {
        Write-Paso "Construyendo imágenes Docker (la app sigue en línea)"
        docker compose build web celery_worker celery_beat
        if ($LASTEXITCODE -ne 0) {
            throw "docker compose build falló (código $LASTEXITCODE). No se activó el aviso de mantenimiento."
        }
    }

    if ($MinutosAviso -gt 0) {
        if (-not $tieneComandoAviso) {
            Write-Warning "El contenedor actual aún no incluye 'aviso_mantenimiento' (primer despliegue); se omitirá el aviso previo."
        } else {
            if ([string]::IsNullOrWhiteSpace($Mensaje)) {
                $Mensaje = "Actualización de POLIDOC en $MinutosAviso minutos. Por favor guarda tus cambios y borradores."
            }
            $ttlMin = $MinutosAviso + 5

            Write-Paso "Activando aviso de mantenimiento ($MinutosAviso min de cuenta regresiva)"
            docker exec -e "POLIDOC_MAINT_MSG=$Mensaje" $ContenedorWeb python manage.py aviso_mantenimiento activar --minutos $ttlMin --cuenta-minutos $MinutosAviso --nivel warning
            if ($LASTEXITCODE -ne 0) {
                throw "No se pudo activar el aviso de mantenimiento en $ContenedorWeb."
            }
            $avisoActivado = $true

            $restantesSeg = $MinutosAviso * 60
            while ($restantesSeg -gt 0) {
                $min = [math]::Floor($restantesSeg / 60)
                $seg = $restantesSeg % 60
                Write-Host ("  Relevo en {0:00}:{1:00} ..." -f $min, $seg) -ForegroundColor Yellow
                $paso = [math]::Min(30, $restantesSeg)
                Start-Sleep -Seconds $paso
                $restantesSeg -= $paso
            }

            Write-Paso "Cambiando aviso a reinicio breve (nivel danger)"
            docker exec -e "POLIDOC_MAINT_MSG=Reinicio breve de POLIDOC en curso. Espera unos segundos antes de guardar." $ContenedorWeb python manage.py aviso_mantenimiento activar --minutos 5 --cuenta-minutos 0 --nivel danger
            if ($LASTEXITCODE -ne 0) {
                Write-Warning "No se pudo actualizar el aviso a nivel danger (código $LASTEXITCODE)."
            }
        }
    }

    $relevoIniciado = $true
    Write-Paso "Reiniciando servicios (docker compose up -d --no-deps)"
    docker compose up -d --no-deps web celery_worker celery_beat
    if ($LASTEXITCODE -ne 0) {
        throw "docker compose up falló (código $LASTEXITCODE)."
    }

    Write-Paso "Esperando disponibilidad de $ContenedorWeb (máx. ${TimeoutHealthSeg}s)"
    $inicio = Get-Date
    while (((Get-Date) - $inicio).TotalSeconds -lt $TimeoutHealthSeg) {
        $estado = (docker inspect --format "{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}" $ContenedorWeb 2>$null)
        if ($estado) {
            $estado = $estado.Trim()
        }
        if ($estado -eq 'healthy' -or $estado -eq 'running') {
            $listo = $true
            Write-Host "  $ContenedorWeb reporta estado: $estado" -ForegroundColor Green
            break
        }
        Start-Sleep -Seconds 3
    }

    if (-not $listo) {
        throw "$ContenedorWeb no alcanzó estado healthy/running en ${TimeoutHealthSeg}s. Revisa 'docker logs $ContenedorWeb'."
    }
    Write-Host ""
    Write-Host "Despliegue completado correctamente." -ForegroundColor Green
}
finally {
    if ($avisoActivado -and (-not $relevoIniciado -or $listo)) {
        Write-Paso "Desactivando aviso de mantenimiento"
        try {
            docker exec $ContenedorWeb python manage.py aviso_mantenimiento desactivar
            if ($LASTEXITCODE -ne 0) {
                Write-Warning "No se pudo desactivar el aviso automáticamente (código $LASTEXITCODE)."
            }
        } catch {
            Write-Warning "No se pudo contactar a $ContenedorWeb para desactivar el aviso; expirará por TTL."
        }
    }
    Pop-Location
}
