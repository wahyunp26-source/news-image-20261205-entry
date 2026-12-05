# Font licences

The glyph atlas in `assets_blob.py` was rendered at build time from the
Liberation font family installed on the build system
(`/usr/share/fonts/truetype/liberation/`):

- Liberation Serif Bold / Regular
- Liberation Sans Bold / Regular

The Liberation fonts are copyright Ascender Corporation and licensed under
the SIL Open Font License, Version 1.1
(https://scripts.sil.org/OFL). The atlas contains only rendered glyph
bitmaps (shapes), not the font files themselves, and the entry runtime
(`main.py`) needs no font files at all.

No other third-party assets are used: every scene, icon, flag and the world
map in the image are drawn from scratch in code.
