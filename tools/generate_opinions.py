"""Spec-030: le pregunta a Dalet (su prompt de personalidad real + el modelo de chat) cuáles son sus opiniones.

Idea de jan: en vez de escribirle opiniones a mano, que las diga ella misma. El resultado NO se usa en vivo:
se guarda en un borrador, jan lo revisa una vez y se congela en data/dalet_opinions.json. Así no cambia
de un día a otro ni se lo puede "enseñar" nadie desde el chat.

Uso (desde la raíz del repo, con DEEPSEEK_API_KEY en .env o en el entorno):
    python tools/generate_opinions.py                 # escribe data/dalet_opinions.draft.json
    python tools/generate_opinions.py --env ../Dalet-Proyect/.env --picks 10

Costo: 2 llamadas a deepseek-flash, unos 6-8k tokens en total (menos de 1 centavo).
"""

import argparse
import json
import os
import re
import sys

import httpx

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from services.nlp.prompting import PromptMixin  # noqa: E402

DEEPSEEK_URL = "https://api.deepseek.com/chat/completions"
CURRENT = os.path.join(ROOT, "data", "dalet_opinions.json")
DRAFT = os.path.join(ROOT, "data", "dalet_opinions.draft.json")

ASK_TOPICS = """Te voy a preguntar tu opinión sincera sobre varios temas. No es una conversación con alguien del chat: es para dejar por escrito lo que TÚ piensas, para que siempre seas la misma.

Reglas:
- Opina como tú, con tu voz y tu postura real. Puedes amar algo, odiarlo o tener una postura matizada, pero ten una postura.
- No opines sobre personas reales concretas, política, religión ni temas sensibles.
- Cada postura en 1 frase corta (máx. 25 palabras), en tercera persona ("le aburren...", "piensa que...") para que sirva de nota sobre ti.
- "strength": 1 si te da un poco igual, 2 si lo sostienes, 3 si es una colina en la que mueres.

Temas:
{topics}

Responde SOLO con JSON: {{"opinions": [{{"id": "...", "stance_es": "...", "stance_en": "...", "strength": 1}}]}} con el mismo id de cada tema."""

ASK_PICKS = """Ahora elige tú {n} temas más sobre los que tengas opiniones fuertes y propias (juegos, música, internet, cultura de Discord, comida, costumbres, lo que sea tuyo). Que no repitan estos: {taken}.

Mismas reglas: nada de personas reales concretas, política, religión ni temas sensibles; 1 frase corta en tercera persona; strength 1-3.
Para cada uno da también "keywords": 3 a 6 palabras o frases cortas en minúsculas (español e inglés) que la gente escribiría al hablar de eso.

Responde SOLO con JSON: {{"opinions": [{{"id": "snake_case", "keywords": ["..."], "stance_es": "...", "stance_en": "...", "strength": 1}}]}}"""


def _load_env(path: str | None) -> None:
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    for candidate in [path, os.path.join(ROOT, ".env")]:
        if candidate and os.path.exists(candidate):
            load_dotenv(candidate)
            return


def _ask(client: httpx.Client, key: str, system: str, prompt: str) -> list[dict]:
    payload = {
        "model": (os.getenv("DEEPSEEK_MODEL") or "deepseek-flash").strip(),
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
        "temperature": 0.8,
        "max_tokens": 8000,
        "response_format": {"type": "json_object"},
    }
    r = client.post(DEEPSEEK_URL, headers={"Authorization": f"Bearer {key}"}, json=payload, timeout=90)
    r.raise_for_status()
    data = r.json()
    usage = data.get("usage", {})
    print(f"  tokens: {usage.get('prompt_tokens')} in / {usage.get('completion_tokens')} out", file=sys.stderr)
    text = data["choices"][0]["message"]["content"] or ""
    text = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M).strip()
    return json.loads(text).get("opinions", [])


def _clean(o: dict) -> dict | None:
    try:
        strength = max(1, min(3, int(o.get("strength") or 2)))
    except (TypeError, ValueError):
        strength = 2
    es, en = str(o.get("stance_es") or "").strip(), str(o.get("stance_en") or "").strip()
    if not o.get("id") or not es or not en:
        return None
    return {"id": str(o["id"]).strip(), "stance_es": es[:200], "stance_en": en[:200], "strength": strength}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--env", help="ruta a un .env con DEEPSEEK_API_KEY")
    ap.add_argument("--picks", type=int, default=10, help="temas extra que elige ella")
    ap.add_argument("--out", default=DRAFT)
    args = ap.parse_args()

    _load_env(args.env)
    key = (os.getenv("DEEPSEEK_API_KEY") or "").strip()
    if not key:
        print("Falta DEEPSEEK_API_KEY (en .env o con --env).", file=sys.stderr)
        return 1

    with open(CURRENT, encoding="utf-8") as fh:
        current = json.load(fh)
    topics = current["opinions"]
    keywords = {o["id"]: o["keywords"] for o in topics}

    system = PromptMixin()._get_system_prompt("Dalet", language="es")
    topic_lines = "\n".join(f"- {o['id']}: {', '.join(o['keywords'][:4])}" for o in topics)

    out = []
    with httpx.Client() as client:
        print("Preguntándole sus opiniones sobre los temas actuales...", file=sys.stderr)
        for o in _ask(client, key, system, ASK_TOPICS.format(topics=topic_lines)):
            c = _clean(o)
            if c and c["id"] in keywords:
                c["keywords"] = keywords[c["id"]]
                c["source"] = "asked"
                out.append(c)
        if args.picks > 0:
            print(f"Pidiéndole que elija {args.picks} temas suyos...", file=sys.stderr)
            taken = ", ".join(o["id"] for o in topics)
            for o in _ask(client, key, system, ASK_PICKS.format(n=args.picks, taken=taken)):
                c = _clean(o)
                kws = [str(k).lower().strip() for k in (o.get("keywords") or []) if str(k).strip()]
                if c and kws and c["id"] not in keywords:
                    c["keywords"] = kws[:6]
                    c["source"] = "her_pick"
                    out.append(c)

    draft = {
        "_help": current.get("_help", ""),
        "_generated": "Escritas por Dalet con su prompt real (tools/generate_opinions.py). Borrador: jan revisa, edita y lo copia a dalet_opinions.json. 'source' se ignora al cargar.",
        "opinions": [
            {
                "id": o["id"],
                "keywords": o["keywords"],
                "stance_es": o["stance_es"],
                "stance_en": o["stance_en"],
                "strength": o["strength"],
                "source": o["source"],
            }
            for o in out
        ],
    }
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(draft, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    print(f"{len(out)} opiniones escritas en {args.out}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
