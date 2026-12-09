# Servidor de Datos - WidgetTipoDeCambio2

Recolector automático en Python + Playwright diseñado para correr en **GitHub Actions** (todos los días, incluidos sábados y domingos) y generar `tasas.json`.

## Cómo probarlo en GitHub Actions (Paso a paso)

1. Crea un nuevo repositorio en tu cuenta de GitHub (público o privado), por ejemplo: `bolivia-tasas-api`.
2. Sube **el contenido de esta carpeta `servidor/`** a la raíz de ese repositorio (asegúrate de incluir la carpeta oculta `.github/workflows/actualizar_tasas.yml`).
3. En GitHub, entra a la pestaña **Actions** de tu repositorio.
4. Si te pide habilitar workflows, acéptalo. Luego haz clic en **"Actualizar Tipos de Cambio"** en el menú izquierdo y presiona el botón **"Run workflow"** para ejecutar la primera prueba manual al instante.
5. Al terminar (~1 minuto), revisa:
   * El **log del paso "Ejecutar scraper de tasas"** para ver cuáles fuentes respondieron `[OK]` y cuáles `[WARN]` desde los servidores de GitHub.
   * El archivo **`tasas.json`** generado en la raíz del repositorio (su URL pública directa será `https://raw.githubusercontent.com/<tu-usuario>/<tu-repo>/main/tasas.json`).

## Frecuencia automática
El workflow está configurado con `cron: "0 */4 * * *"` (cada 4 horas, los 7 días de la semana, incluidos sábados y domingos).
