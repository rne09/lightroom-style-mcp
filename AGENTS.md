# Guía para cualquier IA que trabaje en este proyecto

Lee este archivo completo, después [aprendizaje/ESTILO.md](aprendizaje/ESTILO.md) y [aprendizaje/NOTAS.md](aprendizaje/NOTAS.md). Con eso sabes lo mismo que la IA anterior. Habla con el dueño en español sencillo: es fotógrafo, no programador, y suele dictar por voz.

## Qué estamos haciendo

Un servidor MCP público que aprende a editar como un fotógrafo concreto leyendo su catálogo de Lightroom Classic. Cada tipo de sesión (bodas, XV años, navidad, gastronomía, estudio…) tiene su propio estilo. La meta no es copiar valores típicos, sino que la IA **mire cada foto, entienda qué le falta y haga solo eso**, como lo haría él.

Tu trabajo tiene dos partes:

1. **Mejorar la aplicación**: que aprenda mejor, sugiera mejor y sea más fácil de usar.
2. **Aprender de sus ediciones** y dejar por escrito lo que descubras, para la siguiente IA.

## Cómo quiere que se edite

- Mira la foto original antes de tocarla. Cuida mucho la luz en cámara: algunas fotos solo llevan uno o dos retoques cortos de luz, sombras o contraste, y otras un poco más. Si una foto ya está bien, no la toques.
- Parte de cero y añade solo lo que falte. Compara con fotos de la misma escena que él ya editó.
- Al subir las sombras, el cabello pierde contraste y se ve opaco. Él crea una máscara de cabello por cada persona y le devuelve ahí la sombra. Si no puedes crear esa máscara, no subas sombras o avísale de qué fotos la necesitan.
- **Después de editar, vuelve a mirar la foto** con `review_edit(local_id)`: en qué te pasaste y qué se puede mejorar. Si él la retocó, no la toques; compara su versión con la tuya y anota la diferencia en `aprendizaje/NOTAS.md`. Mira las dos imágenes: los números no muestran una piel rosada ni una distracción en el fondo.
- Respeta la luz buscada (retratos íntimos, noche, luces de colores), pero sin dejar la foto demasiado oscura ni con negros puros. En navidad aclara bastante incluso las fotos de noche.
- La escena cambia el estilo dentro de una misma sesión. Busca primero la escena en «Guía deducida» de `aprendizaje/ESTILO.md` y después ajusta mirando la foto.
- Cada tipo de sesión se aprende y se prueba solo con sus propias fotos. No pruebes lo de navidad con una boda.

## Reglas que no se rompen

- **El repositorio es público.** Nunca subas nombres de clientes o colecciones, fotos, nombres de archivos de fotos, rutas de su equipo, correos, catálogos ni la carpeta `~/.lightroom-style-mcp/`. Llama a las sesiones por su tipo: «una sesión navideña», no por el cliente.
- **Nunca escribas en el `.lrcat`.** Es la base de datos de Lightroom y se puede dañar. Este proyecto la copia y lee la copia.
- **No edites fotos sin que él diga cuáles.** Antes de editar, guarda una copia de sus ajustes. Si él cambió algo mientras tanto, no lo pises.
- **Marca tus ediciones** con el paso de historial `Estilo aprendido (MCP)`. Sin esa marca, el programa aprendería de la IA como si fuera él. Cuando él retoca una de esas fotos, sí se aprende. Copiar y pegar ajustes en la ventana de Lightroom **no** deja la marca: usa `apply_develop_settings` con `history_name`.
- Di la verdad sobre los resultados: con pocas fotos hay pistas, no reglas.

## Qué puedes hacer según dónde estés

- **En su Mac, con acceso a esta carpeta:** todo lo de abajo.
- **Solo con GitHub, sin su Mac:** puedes mejorar el código, las pruebas y la documentación. No puedes ver su catálogo ni sus fotos; no inventes datos de estilo ni cambies `aprendizaje/ESTILO.md`.

## Al empezar

```bash
git pull --rebase
uv run pytest -q
```

Puede haber otra IA trabajando en la misma carpeta. Mira `git status` y no deshagas cambios que no hiciste.

## Al terminar

El dueño pidió que todo lo aprendido quede aquí y se suba a GitHub. Hazlo así:

1. Añade a `aprendizaje/NOTAS.md` lo que descubriste, con fecha y en cuántas fotos se basa. Corrige lo que resultó falso en lugar de acumular contradicciones.
2. Si él te explicó una regla con sus palabras, guárdala con la herramienta `save_rule`. Lo que deduzcas tú va con `deduced=True`.
3. Ejecuta las pruebas, prepara la subida y haz commit:

   ```bash
   uv run pytest -q
   uv run lightroom-style-mcp publicar
   ```

   Vuelve a ejecutar `publicar` después del commit y encadénalo con la subida, para que no suba si falla: `uv run lightroom-style-mcp publicar && git push`.

   `publicar` actualiza `aprendizaje/ESTILO.md` y revisa que no haya datos privados. **Si dice «NO SUBIR», arréglalo antes de seguir.** Solo reconoce lo que está en su catálogo; lee tú también los cambios.
4. Sube a `main`. Nunca uses `--force`.

## Cómo está hecho

Python 3.10 o superior, con `uv`. Está todo en `src/lightroom_style_mcp/`:

| Archivo | Qué hace |
|---|---|
| `catalog.py`, `lua.py` | Copian el catálogo (SQLite) y leen ajustes e historial |
| `categories.py` | Deduce el tipo de sesión por conjunto, colección, palabras clave o carpeta |
| `style.py` | Calcula el estilo por tipo de sesión y las sugerencias |
| `memory.py` | Memoria permanente: lo aprendido sobrevive aunque cambie el catálogo |
| `cuando.py` | Mide la luz del original y busca **cuándo** usa cada ajuste (mínimo 15 fotos) |
| `previews.py` | Muestra la foto original y la editada sin capturas de pantalla |
| `watch.py` | `lightroom-style-mcp watch`: aprende mientras él edita |
| `publicar.py` | `lightroom-style-mcp publicar`: resumen público y control de privacidad |
| `server.py` | Las herramientas MCP |

Lo privado vive en `~/.lightroom-style-mcp/`: `memoria.db`, `perfil_estilo.json`, `perfil_base.json` (trabajos anteriores que ya no están en el catálogo; no se puede reconstruir), `config.json` y `copias/`.

## Aplicar ajustes en Lightroom

Este MCP solo lee. Para escribir se usa otro, [lightroom-classic-mcp](https://github.com/4xiomdev/lightroom-classic-mcp), con su complemento dentro de Lightroom:

- Llama a `apply_develop_settings` con `local_ids`, `settings` y `history_name="Estilo aprendido (MCP)"`.
- Usa los nombres del catálogo (`Exposure2012`, `Highlights2012`…). Con `Exposure` a secas, Lightroom no hace nada y no avisa. Vuelve a leer los ajustes para comprobarlo.
- El recorte también se puede escribir: `CropLeft`, `CropTop`, `CropRight` y `CropBottom` van de 0 a 1 y `CropAngle` son grados. En las verticales se refieren a la foto tumbada, como sale del sensor: hay que girar las coordenadas. Con ángulo, son dos esquinas opuestas del recorte ya girado. Comprobado en 219 fotos.
- Para muchas fotos usa `batch_apply_develop_operations`, con unas 50 por llamada. Después de cada tanda, vuelve a leer el catálogo.
- `export_photos` puede dar error de conexión y seguir exportando por detrás. Mira la carpeta antes de repetirlo.
- Lightroom acepta un solo programa conectado a la vez.
- Si no conecta y Lightroom está abierto, puede ser que su cliente rechace conexiones de más de una hora (`max_port_file_age_s`). Prueba primero `Lightroom MCP: Restart Bridge` en el menú de extras de módulos.
- Si una llamada se queda colgada sin error, es ese mismo límite: el cliente espera para siempre. Cancélala y usa su propia clase `AsyncLightroomBridge(BridgeConfig(max_port_file_age_s=1e9))` desde un script con el Python de su `.venv`: `develop.apply_settings` y `catalog.export_photos`. Así 26 fotos se aplicaron en segundos. Compruébalo al empezar, no después de esperar.
- El puente no importa fotos: pide al dueño que las importe él.
- Su código permite seleccionar a la persona entera, pero no solo el cabello. No se han probado las máscaras.

## Ideas pendientes

- Sugerir lo mínimo para cada foto, en lugar de la lista completa de valores típicos.
- Juntar las correcciones de muchas fotos (`review_edit` las muestra de una en una) y usarlas para sugerir mejor.
- Encontrar una forma segura de crear la máscara de cabello.
- Usar la sesión reciente antes de las 15 fotos cuando contradice a los trabajos anteriores.
- Separar el estilo por cámara cuando haya más de una.
