"""Function-level chunking of Python source via tree-sitter.

Why chunk by function instead of fixed-size windows?
  - Retrieval context should be *semantically whole*. A function is the natural unit
    a reviewer reasons about; a 512-token window can split a function mid-body and
    retrieve half of two unrelated functions.
  - tree-sitter gives us a real parse tree, so we get exact start/end lines and the
    symbol name for free — useful when we later show "related code" to the LLM.

v1 scope: Python only. Adding a language = add its grammar + the same node-type walk.
Files that fail to parse fall back to a single whole-file chunk (never silently dropped).
"""
from dataclasses import dataclass
from tree_sitter import Parser, Language
import tree_sitter_python as tspython

_PY_LANGUAGE = Language(tspython.language())
_parser = Parser(_PY_LANGUAGE)

# Node types that represent a "definition" we want as its own chunk.
_DEF_TYPES = {"function_definition", "class_definition"}


@dataclass
class Chunk:
    file_path: str
    symbol: str | None
    start_line: int   # 1-based, inclusive
    end_line: int
    content: str


def _node_name(node, source: bytes) -> str | None:
    name = node.child_by_field_name("name")
    return source[name.start_byte:name.end_byte].decode("utf-8", "replace") if name else None


def chunk_python(file_path: str, source: str) -> list[Chunk]:
    src = source.encode("utf-8")
    try:
        tree = _parser.parse(src)
    except Exception:
        return [_whole_file(file_path, source)]

    chunks: list[Chunk] = []

    def walk(node):
        for child in node.children:
            if child.type in _DEF_TYPES:
                # class_definition: we still descend to capture its methods as separate
                # chunks, but also keep the class header/docstring as its own chunk.
                text = src[child.start_byte:child.end_byte].decode("utf-8", "replace")
                chunks.append(Chunk(
                    file_path=file_path,
                    symbol=_node_name(child, src),
                    start_line=child.start_point[0] + 1,
                    end_line=child.end_point[0] + 1,
                    content=text,
                ))
                if child.type == "class_definition":
                    walk(child)  # pull out methods too
            else:
                walk(child)

    walk(tree.root_node)

    # If a file is all top-level code (a script), we still want it retrievable.
    if not chunks:
        chunks.append(_whole_file(file_path, source))
    return chunks


def _whole_file(file_path: str, source: str) -> Chunk:
    return Chunk(file_path, None, 1, source.count("\n") + 1, source)
