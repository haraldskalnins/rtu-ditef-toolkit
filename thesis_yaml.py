"""Helpers for reading thesis YAML content."""
import csv
from pathlib import Path
from yaml.nodes import MappingNode, ScalarNode, SequenceNode


def load_csv_tables(data, root):
    """Resolve CSV-backed tables without allowing paths outside the project."""
    root = Path(root).resolve()

    def visit(value):
        if isinstance(value, dict):
            if value.get("type") == "table" and "csv" in value:
                name = value["csv"]
                relative = Path(name)
                if not relative.parts or relative.is_absolute() or relative.drive or ".." in relative.parts or "\\" in name:
                    raise ValueError(f"Use a project-relative CSV path: {name}")
                path = (root / relative).resolve()
                if not path.is_relative_to(root):
                    raise ValueError(f"CSV path leaves the project: {name}")
                try:
                    with path.open(encoding="utf-8-sig", newline="") as source:
                        rows = list(csv.reader(source, strict=True))
                except (OSError, UnicodeError, csv.Error) as exc:
                    raise ValueError(f"Cannot read table CSV '{name}': {exc}") from exc
                if not rows or not rows[0] or any(not cell.strip() for cell in rows[0]):
                    raise ValueError(f"Table CSV '{name}' needs a heading in each column")
                if any(len(row) != len(rows[0]) for row in rows[1:]):
                    raise ValueError(f"Each row in table CSV '{name}' must match its heading count")
                value["columns"] = [{"title": cell} for cell in rows[0]]
                value["rows"] = rows[1:]
            for child in list(value.values()):
                visit(child)
        elif isinstance(value, list):
            for child in value:
                visit(child)

    visit(data)


def normalize_content_colons(node, data, text):
    """Interpret a plain sentence with ': ' in a content list as paragraph text."""
    if isinstance(node, MappingNode) and isinstance(data, dict):
        for key_node, value_node in node.value:
            key = key_node.value
            if key == "content" and isinstance(value_node, SequenceNode) and isinstance(data.get(key), list):
                for index, item in enumerate(value_node.value):
                    value = data[key][index]
                    if not isinstance(item, MappingNode) or item.flow_style or len(item.value) != 1 or not isinstance(value, dict):
                        continue
                    left, right = item.value[0]
                    if (isinstance(left, ScalarNode) and left.style is None and isinstance(right, ScalarNode)
                            and left.value not in {"type", "id", "text", "tex", "file", "csv", "caption", "columns", "rows", "items", "source"}):
                        data[key][index] = text[item.start_mark.index:item.end_mark.index].strip()
            if key in data:
                normalize_content_colons(value_node, data[key], text)
    elif isinstance(node, SequenceNode) and isinstance(data, list):
        for item, value in zip(node.value, data):
            normalize_content_colons(item, value, text)

