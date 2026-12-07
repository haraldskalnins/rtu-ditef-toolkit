# University guidelines

This directory is the starting place for university-specific material. `rtu_ditef/` contains RTU DITEF work types, page limits, translated labels, validation, rendering, schema, and LaTeX resources.

To prepare another university profile:

1. Add a directory here for its guidelines and record the source, publication date, and applicable programme.
2. Describe the required document structure, page layout, title pages, citation style, and validation rules. Keep any source documents only when you have permission to distribute them.
3. Compare those requirements with the existing RTU output and add representative examples and tests.
4. Adapt the renderer, validator, schema, and LaTeX templates where the rules differ.

Adding a directory or a Python file alone does not activate a new profile. The application currently selects RTU DITEF directly; it does not yet support choosing a university. The desktop adapter and CLI also retain RTU-specific packaging and some structural assumptions that must be generalized when a second profile is added.

`active.py` is the current profile integration point. It exposes the active profile's renderer, validation, build resources, and export functions to the engine. A future selection mechanism must update both this integration and the schema bundled by the editor.
