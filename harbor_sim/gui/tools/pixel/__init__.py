"""Build-time tools for the pixel skin (Pillow and numpy allowed here only).

slices.py reads the Mati Studio "Pixel Harbor & Ships" pack straight from its zips and renders
any voxel-slice model at any angle; palette.py holds the colour maps and the pack's outline and
shade rules; compose.py builds the boards and islands, and pieces.py the pieces, both as tables
of parameters fed to that one renderer. The pack is licensed to the user: its files and anything
built from them stay out of git (gui/assets/pixel/ is ignored)."""
