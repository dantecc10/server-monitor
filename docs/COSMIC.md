# Edición COSMIC DE

La edición COSMIC se lanza con `python -m server_monitor --cosmic`.

## Estado de libcosmic

`libcosmic` es el toolkit nativo de COSMIC DE (System76). Actualmente noexpone bindings estables de GObject Introspection para Python en la mayoría de distribuciones, por lo que el proyecto incluye una **capa de compatibilidad**:

- `server_monitor/ui/cosmic/compat.py` detecta si existen namespaces `Cosmic`/`Cosmic1`/`CosmicApp`.
- Si están disponibles (`COSMIC_NATIVE=True`), la capa permitirá migrar la UI a widgets nativos sin tocar el core.
- Si no, se usa GTK4/libadwaita con tokens de diseño COSMIC (`COSMIC_TOKENS`) y se identifica como `gtk4-libadwaita-fallback`.

## Tokens de diseño

| Token | Valor |
|---|---|
| accent | `#7dd3fc` |
| background | `#111827` |
| surface | `#1f2937` |
| text | `#f3f4f6` |
| radius | 12 px |
| spacing | 8 px |

## Paridad de funciones

La edición COSMIC hereda de la edición GNOME: dashboard, puertos, terminal VTE, snippets, credenciales, túneles, Team, logs y gráficas. La diferencia es la capa visual y el título de la ventana.

## Migración futura

Cuando `libcosmic` tenga bindings Python estables:

1. Sustituir `GnomeWindow` por `CosmicWindow` nativa en `cosmic/app.py`.
2. Mantener `compat.py` como detector y `COSMIC_TOKENS` como puente de estilos.
3. El core (`core/`) permanece intacto.
