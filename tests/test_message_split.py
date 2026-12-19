"""Partir respuestas largas en trozos de <=2000 caracteres sin romper bloques de código."""

import re

from services.message_split import split_message


def _strip_repairs(chunks):
    """Quita los cierres/aperturas de ``` añadidos en los cortes para comparar con el original."""
    out = []
    for i, c in enumerate(chunks):
        if i > 0 and chunks[i - 1].endswith("\n```") and c.startswith("```"):
            c = c.split("\n", 1)[1]
        if i < len(chunks) - 1 and c.endswith("\n```") and chunks[i + 1].startswith("```"):
            c = c[: -len("\n```")]
        out.append(c)
    return out


def test_short_text_is_one_chunk_and_empty_is_none():
    assert split_message("hola") == ["hola"]
    assert split_message("") == []
    assert split_message("x" * 2000) == ["x" * 2000]


def test_prefers_paragraph_then_newline_then_space():
    para = ("a" * 1500) + "\n\n" + ("b" * 1000)
    chunks = split_message(para)
    assert chunks == [("a" * 1500) + "\n\n", "b" * 1000]

    words = " ".join(["palabra"] * 600)  # ~4800 caracteres sin saltos
    chunks = split_message(words)
    assert all(0 < len(c) <= 2000 for c in chunks)
    assert "".join(chunks) == words
    assert all(not c.startswith("alabra") for c in chunks)  # nunca parte una palabra


def test_hard_cut_as_last_resort():
    blob = "z" * 4500
    chunks = split_message(blob)
    assert [len(c) for c in chunks] == [2000, 2000, 500]
    assert "".join(chunks) == blob


def test_code_fence_is_closed_and_reopened_with_language():
    code = "\n".join(f"print({i})  # linea de prueba numero {i}" for i in range(150))
    text = "mira esto:\n```python\n" + code + "\n```\nlisto"
    chunks = split_message(text)
    assert len(chunks) >= 3
    assert all(0 < len(c) <= 2000 for c in chunks)
    for c in chunks:
        assert c.count("```") % 2 == 0, c[:80]  # cada trozo deja los bloques cerrados
    assert chunks[1].startswith("```python\n")
    joined = "".join(_strip_repairs(chunks))
    assert re.sub(r"\s+", "", joined) == re.sub(r"\s+", "", text)


def test_no_empty_or_whitespace_chunks():
    text = ("hola mundo " * 250) + "\n\n\n\n" + ("adios " * 300)
    chunks = split_message(text)
    assert all(c.strip() for c in chunks)
    assert all(len(c) <= 2000 for c in chunks)
