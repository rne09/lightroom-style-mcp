# lightroom-style-mcp

**Servidor MCP que aprende tu estilo de edición en Lightroom Classic** y ayuda a una IA (Claude u otra compatible con MCP) a editar como tú.

En lugar de mostrarle capturas de pantalla a la IA, este MCP lee tu **catálogo de Lightroom** directamente. Ahí Lightroom guarda cada ajuste de cada foto y todo el historial de pasos. Con eso aprende, por tipo de sesión (XV años, bodas, estudio, gastronomía, baby shower…):

- cómo manejas el **balance de blancos** según la luz con la que llegó la foto
- cuánto corriges la **exposición** (y cómo cambia con el ISO)
- tus **altas luces, sombras, blancos, negros y contraste**
- tu **HSL** (por ejemplo, cómo tratas los naranjas de la piel), **gradación de color**, viñeta, grano y nitidez
- qué **máscaras** usas (Sujeto, Cielo, degradados…) y qué ajustes locales les pones
- en qué **orden** trabajas y si sueles sincronizar o pegar ajustes

> El catálogo **nunca se modifica**: el MCP copia el `.lrcat` a una carpeta temporal y lee esa copia.

## Cómo funciona

```
Catálogo .lrcat (SQLite) ──► ajustes finales + historial ──┐
Vistas previas de Lightroom ──► cómo quedó la foto ────────┼──► perfil de estilo por tipo de sesión
RAW original (JPEG incrustado) ──► cómo salió de cámara ───┘          (~/.lightroom-style-mcp/perfil_estilo.json)
                                                                              │
                                                       suggest_edit ◄─────────┘
                                                            │
                                MCP lightroom-classic ◄─────┘ (opcional, aplica los ajustes en vivo)
```

## Requisitos

- macOS o Windows con **Lightroom Classic** (no el Lightroom de la nube)
- [uv](https://docs.astral.sh/uv/) (instala Python solo): `curl -LsSf https://astral.sh/uv/install.sh | sh`
- Un cliente MCP: Claude Desktop, Claude Code, etc.

## Instalación

### Claude Code

```bash
claude mcp add lightroom-style -- uvx --from git+https://github.com/rne09/lightroom-style-mcp lightroom-style-mcp
```

### Claude Desktop

Edita `~/Library/Application Support/Claude/claude_desktop_config.json` (en Windows: `%APPDATA%\Claude\claude_desktop_config.json`):

```json
{
  "mcpServers": {
    "lightroom-style": {
      "command": "uvx",
      "args": ["--from", "git+https://github.com/rne09/lightroom-style-mcp", "lightroom-style-mcp"]
    }
  }
}
```

El catálogo se busca solo en `~/Pictures/Lightroom/`. Si lo tienes en otro lugar, añade
`"env": { "LR_CATALOG": "/ruta/a/tu/Catalogo.lrcat" }` o pídele a la IA que use `set_catalog_path`.

## Uso

Háblale a la IA con normalidad:

1. *"¿Qué catálogo estás leyendo?"* → `catalog_info`
2. *"Revisa mis sesiones y dime de qué tipo es cada una"* → `list_sessions`
3. *"Aprende mi estilo"* → `learn_style`
4. *"¿Cómo edito los XV años?"* → `get_style("xv_anos")`
5. *"Mira la foto 1234 antes y después"* → `view_photo(1234, "ambas")`
6. *"Edita esta foto como yo"* → `suggest_edit(local_id)` y, si tienes el MCP de control de Lightroom, se aplica con `apply_develop_settings`

### Aprender mientras editas

```bash
uvx --from git+https://github.com/rne09/lightroom-style-mcp lightroom-style-mcp watch
```

Vuelve a aprender cada vez que Lightroom guarda cambios en el catálogo.

### Herramientas

| Herramienta | Qué hace |
|---|---|
| `catalog_info` | Catálogo en uso, número de fotos y fotos editadas |
| `set_catalog_path` | Elegir otro catálogo |
| `list_sessions` | Colecciones y conjuntos con el tipo de sesión detectado |
| `set_collection_category` | Corregir a mano el tipo de una colección (ej. `Marca X` → `producto`) |
| `add_category_keywords` | Enseñar palabras nuevas para reconocer una categoría |
| `list_categories` | Ver las categorías y palabras que reconoce |
| `find_photos` | Buscar fotos por colección o categoría |
| `learn_style` | Analizar todas las fotos editadas y guardar tu perfil |
| `get_style` | Ver tu estilo general o de una categoría |
| `get_photo_edit` | Ajustes, máscaras e historial de una foto |
| `view_photo` | Ver la foto editada (vista previa de Lightroom) y/o el original del RAW |
| `analyze_photo` | Brillo, contraste, histograma, recortes y dominante de color |
| `suggest_edit` | La foto original y tu referencia de estilo, para elegir solo los ajustes que esa foto necesita |
| `review_edit` | Revisar una foto después de editarla: cómo quedó y, si la retocaste, en qué se pasó o se quedó corta la IA |
| `save_rule` | Guardar una regla tuya explicada con palabras (ej. "si subo sombras, recupero el cabello con una máscara"). Lo que deduce la IA se guarda aparte |
| `compare_to_style` | Qué deslizadores de una foto se salen de tu rango habitual |

## Seguir mejorándolo con cualquier IA

[AGENTS.md](AGENTS.md) explica a cualquier IA qué es el proyecto, cómo trabajar en él y qué reglas seguir. Lo aprendido hasta ahora está en [aprendizaje/](aprendizaje/). Para continuar, pídele: *«Lee AGENTS.md y sigue mejorando el proyecto»*.

Antes de subir cambios, `uv run lightroom-style-mcp publicar` actualiza ese resumen y avisa si hay nombres de clientes u otros datos privados.

## Cómo reconoce el tipo de sesión

En este orden:

1. **Asignación manual** con `set_collection_category`.
2. **Conjunto de colecciones** (el "set"): crea conjuntos como `XV años`, `Bodas`, `Estudio`, `Gastronomía`, `Baby shower` y mete dentro las colecciones de cada cliente. Es la forma más exacta.
3. **Nombre de la colección**: `Sofía Quinces`, `Laura 15s`, `Mateo Primera Comunión`, `Lucas 2 meses`…
4. **Palabras clave** de las fotos.
5. **Carpeta** donde está el archivo, p. ej. `Trabajos/Quinceaños/…`.

Categorías incluidas: `xv_anos`, `boda`, `baby_shower`, `bebe`, `maternidad`, `religioso`, `grado`, `cumpleanos`, `navidad`, `estudio`, `gastronomia`, `producto`, `retrato`, `familia`, `evento`. Puedes crear las tuyas.

### Crear conjuntos de colecciones en Lightroom Classic

1. Ve al módulo **Biblioteca**.
2. En el panel izquierdo, en **Colecciones**, pulsa el **+**.
3. Elige **Crear conjunto de colecciones…** y ponle nombre (ej. `XV años`).
4. **Arrastra** las colecciones de tus clientes encima del conjunto.

## Privacidad

- Tu perfil, tus asignaciones y la ruta del catálogo se guardan en `~/.lightroom-style-mcp/`, **fuera** de este repositorio.
- Los ajustes de cada foto editada se recuerdan en `memoria.db` (sin imágenes), así que puedes vaciar, renombrar o cambiar de catálogo sin perder lo aprendido. Para empezar de cero, borra `memoria.db` y `perfil_base.json`.
- No se sube nada a internet. Las imágenes solo se envían al modelo de IA cuando tú usas `view_photo`.

## Combinar con un MCP que controle Lightroom

Este MCP **lee y aprende**. Para **aplicar** ajustes en vivo necesitas además un MCP con plugin puente para Lightroom Classic
(que exponga `apply_develop_settings`). Los `local_id` de este MCP son los mismos que usa el SDK de Lightroom.

## Desarrollo

```bash
git clone https://github.com/rne09/lightroom-style-mcp
cd lightroom-style-mcp
uv sync
uv run --group dev pytest
```

## Ideas para siguientes versiones

- Aprender del "antes" de cada foto (histograma del RAW) para predecir la corrección exacta.
- Detectar tonos de piel y cómo los corriges.
- Exportar tu estilo como preset `.xmp` por categoría.
- Soporte para Lightroom (nube) vía API de Adobe.

## Licencia

MIT
