"""Laboratorio de replays (Spec-032, fase 0). NO lo carga el bot.

Uso:
    python -m tools.replay_lab.run C:\\Users\\juans\\Documents\\Dalet-replays
    python -m tools.replay_lab.run <carpeta1> <carpeta2> --out <carpeta_reporte>

Por cada .osr: lo lee de forma segura, busca el mapa por MD5 en la API v2 (credenciales del .env,
mismo cliente compartido que el bot), baja el .osu, verifica el MD5, juzga con el juez mínimo y
compara con los conteos del replay. Escribe report.md y report.csv en la carpeta de salida.
Los replays nunca se copian ni se suben a ningún lado; los .osu bajados se guardan en <salida>/.cache.
"""

import argparse
import asyncio
import csv
import hashlib
import json
import os
import statistics
import subprocess
import sys
import time

from tools.replay_lab import beatmap as bmod
from tools.replay_lab import judge as jmod
from tools.replay_lab import judge_stable as jsmod
from tools.replay_lab import osr as osrmod

CSV_FIELDS = [
    "file",
    "client",
    "passed",
    "mods",
    "rate",
    "size_kb",
    "frames",
    "objects",
    "parse_ms",
    "judge_ms",
    "ref_300",
    "ref_100",
    "ref_50",
    "ref_miss",
    "sim_300",
    "sim_100",
    "sim_50",
    "sim_miss",
    "match",
    "miss_match",
    "abs_diff",
    "ref_combo",
    "sim_combo",
    "combo_match",
    "engine",
    "ur_real",
    "mean_error_ms",
    "ci95_low",
    "ci95_high",
    "hits",
    "notelocks",
    "ext_judge",
    "ext_match",
    "ext_abs_diff",
    "ext_combo",
    "ext_ms",
    "note",
]


def _p95(values):
    if not values:
        return None
    v = sorted(values)
    return v[min(len(v) - 1, int(round(0.95 * (len(v) - 1))))]


class MapSource:
    """Busca y cachea el .osu de cada MD5."""

    def __init__(self, cache_dir: str):
        self.cache_dir = cache_dir
        os.makedirs(cache_dir, exist_ok=True)
        self._svc = None

    def _service(self):
        if self._svc is None:
            from dotenv import load_dotenv

            load_dotenv()
            cid, secret = os.getenv("OSU_CLIENT_ID"), os.getenv("OSU_CLIENT_SECRET")
            if not cid or not secret:
                raise RuntimeError("faltan OSU_CLIENT_ID / OSU_CLIENT_SECRET en el .env")
            from services.osu_service import OsuService

            self._svc = OsuService(int(cid), secret)
        return self._svc

    async def get(self, md5: str) -> tuple[str | None, str]:
        path = os.path.join(self.cache_dir, f"{md5}.osu")
        if os.path.exists(path):
            with open(path, "rb") as f:
                return f.read().decode("utf-8", errors="replace"), "cache"
        svc = self._service()
        try:
            bm = await svc._get("beatmaps/lookup", params={"checksum": md5})
        except Exception as e:
            return None, f"mapa no encontrado por MD5 ({type(e).__name__})"
        bid = (bm or {}).get("id")
        if not bid:
            return None, "mapa no encontrado por MD5"
        raw = await svc.get_osu_file_bytes(int(bid))
        if not raw:
            return None, f"no se pudo bajar el .osu {bid}"
        if hashlib.md5(raw).hexdigest() != md5:
            return None, f"MD5 distinto: el mapa {bid} cambió desde el replay"
        with open(path, "wb") as f:
            f.write(raw)
        return raw.decode("utf-8", errors="replace"), f"api ({bid})"

    async def close(self):
        if self._svc is not None and getattr(self._svc, "_http", None) is not None:
            await self._svc._http.aclose()


def _find_counts(data) -> tuple[dict | None, int | None]:
    """Busca great/ok/meh/miss y el combo máximo en el JSON de osu-replay-judge (sea cual sea el anidado)."""
    if not isinstance(data, dict):
        return None, None
    combo = None
    for key in ("max_combo", "maxCombo", "combo_max"):
        if isinstance(data.get(key), (int, float)):
            combo = int(data[key])
    if all(k in data for k in ("great", "ok", "meh", "miss")):
        return {
            "300": int(data["great"]),
            "100": int(data["ok"]),
            "50": int(data["meh"]),
            "miss": int(data["miss"]),
        }, combo
    if all(k in data for k in ("count_300", "count_100", "count_50", "count_miss")):
        return {
            "300": int(data["count_300"]),
            "100": int(data["count_100"]),
            "50": int(data["count_50"]),
            "miss": int(data["count_miss"]),
        }, combo
    for v in data.values():
        counts, c2 = _find_counts(v)
        if counts is not None:
            return counts, combo if combo is not None else c2
    return None, combo


def run_external(osr_path: str, osu_path: str, classic: bool) -> dict:
    """Opcional: si REPLAY_JUDGE_BIN apunta a osu-replay-judge, lo corre (modo classic para stable/CL)
    y devuelve sus conteos. Uso del binario: `osu_replay_judge <mapa.osu> <replay.osr> --mode classic --json`."""
    binary = os.getenv("REPLAY_JUDGE_BIN")
    if not binary:
        return {}
    t0 = time.perf_counter()
    try:
        cmd = [binary, osu_path, osr_path, "--mode", "classic" if classic else "lazer", "--json"]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        ms = round((time.perf_counter() - t0) * 1000, 1)
        out = (proc.stdout or "").strip()
        try:
            data = json.loads(out)
        except ValueError:
            err = (proc.stderr or out or f"exit {proc.returncode}").strip().splitlines()
            return {"text": (err[-1] if err else "")[:80], "ms": ms}
        counts, combo = _find_counts(data)
        if counts is None:
            return {"text": "json sin conteos", "ms": ms}
        return {
            "counts": counts,
            "combo": combo,
            "ms": ms,
            "text": "/".join(str(counts[k]) for k in ("300", "100", "50", "miss")),
        }
    except Exception as e:
        return {"text": f"error: {type(e).__name__}"}


async def analyze(path: str, maps: MapSource) -> dict:
    row = {k: "" for k in CSV_FIELDS}
    row["file"] = os.path.basename(path)
    t0 = time.perf_counter()
    try:
        info = osrmod.load(path)
    except Exception as e:
        row["note"] = f"no se pudo leer: {e}"
        return row
    row["parse_ms"] = round((time.perf_counter() - t0) * 1000, 1)
    row["client"] = "lazer" if info.is_lazer else "stable"
    if info.reader != "osrparse":
        row["note"] = "cabecera sin osrparse (no acepta tiempos con decimales); "
    row["size_kb"] = round(info.file_size / 1024, 1)
    row["frames"] = len(info.frames)
    if info.mode != 0:
        row["note"] = "solo osu!standard en esta fase"
        return row
    row["passed"] = "no" if str((info.lazer or {}).get("rank", "")).upper() == "F" else "yes"
    mods = osrmod.mod_list(info)
    rate = osrmod.clock_rate(info)
    row["mods"] = "".join(mods) or "NM"
    row["rate"] = rate
    ref = osrmod.lazer_counts(info) or {k: info.counts[k] for k in ("300", "100", "50", "miss")}
    for k in ("300", "100", "50", "miss"):
        row[f"ref_{k}"] = ref[k]
    unsupported = {"RX", "AP", "AT", "CN", "TP", "SO"} & set(mods)
    if unsupported:
        row["note"] = f"mods no soportados: {''.join(sorted(unsupported))}"
        return row
    text, source = await maps.get(info.beatmap_md5)
    if text is None:
        row["note"] = source
        return row
    t1 = time.perf_counter()
    bm = bmod.parse(text)
    timed_heads = info.is_lazer and "CL" not in mods
    if timed_heads:
        res = jmod.judge(bm, info.frames, mods, rate, timed_heads=True)
        row["engine"] = "mínimo (lazer)"
    else:  # stable o lazer con Classic: sliders con ticks, repeticiones y cola
        res = jsmod.judge(bm, info.frames, mods, rate)
        row["engine"] = "stable (python)"
    row["judge_ms"] = round((time.perf_counter() - t1) * 1000, 1)
    row["objects"] = res.objects
    for k in ("300", "100", "50", "miss"):
        row[f"sim_{k}"] = res.counts[k]
    row["match"] = "yes" if all(res.counts[k] == ref[k] for k in ref) else "no"
    row["miss_match"] = "yes" if res.counts["miss"] == ref["miss"] else "no"
    row["abs_diff"] = sum(abs(res.counts[k] - ref[k]) for k in ref)
    row["ref_combo"] = info.max_combo
    if res.max_combo is not None:
        row["sim_combo"] = res.max_combo
        row["combo_match"] = "yes" if res.max_combo == info.max_combo else "no"
    row["ur_real"] = round(res.ur, 1) if res.ur is not None else ""
    row["mean_error_ms"] = round(res.mean_error, 2) if res.mean_error is not None else ""
    if res.ci95:
        row["ci95_low"], row["ci95_high"] = round(res.ci95[0], 2), round(res.ci95[1], 2)
    row["hits"] = len(res.errors_real)
    row["notelocks"] = res.notelocks
    ext = run_external(path, os.path.join(maps.cache_dir, f"{info.beatmap_md5}.osu"), classic=not timed_heads)
    row["ext_judge"] = ext.get("text", "")
    row["ext_ms"] = ext.get("ms", "")
    if ext.get("counts"):
        row["ext_match"] = "yes" if all(ext["counts"][k] == ref[k] for k in ref) else "no"
        row["ext_abs_diff"] = sum(abs(ext["counts"][k] - ref[k]) for k in ref)
        if ext.get("combo") is not None:
            row["ext_combo"] = ext["combo"]
    return row


def write_reports(rows: list[dict], out_dir: str) -> str:
    csv_path = os.path.join(out_dir, "report.csv")
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=CSV_FIELDS)
        w.writeheader()
        w.writerows(rows)

    judged = [r for r in rows if r["match"] in ("yes", "no")]
    lines = ["# Laboratorio de replays (Spec-032, fase 0)", ""]
    lines.append(f"Replays leídos: **{len(rows)}** · juzgados: **{len(judged)}**")
    lines.append("")
    lines.append(
        "| Motor | Cliente | Juzgados | Exacto (300/100/50/miss) | Misses iguales | Combo igual | Diferencia media | p95 ms |"
    )
    lines.append("| :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: |")
    for client in ("stable", "lazer"):
        sub = [r for r in judged if r["client"] == client]
        if not sub:
            lines.append(f"| Python | {client} | 0 | — | — | — | — | — |")
            continue
        exact = sum(r["match"] == "yes" for r in sub)
        miss = sum(r["miss_match"] == "yes" for r in sub)
        combos = [r for r in sub if r["combo_match"] in ("yes", "no")]
        combo = f"{sum(r['combo_match'] == 'yes' for r in combos)} / {len(combos)}" if combos else "—"
        diff = statistics.fmean(float(r["abs_diff"]) for r in sub)
        p95 = _p95([float(r["parse_ms"] or 0) + float(r["judge_ms"] or 0) for r in sub])
        engine = sub[0]["engine"]
        lines.append(
            f"| Python: {engine} | {client} | {len(sub)} | {exact} ({exact / len(sub):.0%}) | {miss} ({miss / len(sub):.0%}) "
            f"| {combo} | {diff:.1f} | {p95:.0f} |"
        )
    for client in ("stable", "lazer"):
        sub = [r for r in judged if r["client"] == client and r["ext_match"] in ("yes", "no")]
        if not sub:
            continue
        exact = sum(r["ext_match"] == "yes" for r in sub)
        combos = [r for r in sub if r["ext_combo"] != ""]
        combo = f"{sum(int(r['ext_combo']) == int(r['ref_combo']) for r in combos)} / {len(combos)}" if combos else "—"
        diff = statistics.fmean(float(r["ext_abs_diff"]) for r in sub)
        p95 = _p95([float(r["ext_ms"] or 0) for r in sub])
        lines.append(
            f"| osu-replay-judge | {client} | {len(sub)} | {exact} ({exact / len(sub):.0%}) | — | {combo} | {diff:.1f} | {p95:.0f} |"
        )
    passed = [r for r in judged if r["client"] == "lazer" and r["passed"] == "yes"]
    if passed:
        exact = sum(r["match"] == "yes" for r in passed)
        lines.append("")
        lines.append(
            f"Solo jugadas de lazer **pasadas** (en un fail, lazer deja de juzgar en el momento exacto del fail "
            f"y el juez corta por el último frame): **{exact} / {len(passed)} exactas ({exact / len(passed):.0%})**."
        )
    lines.append("")
    lines.append("Criterio de la spec (sección 7): ≥ 90% exacto en stable y ≥ 95% en lazer para usar un motor.")
    sizes = [float(r["size_kb"]) for r in rows if r["size_kb"] != ""]
    if sizes:
        lines.append(f"Tamaño de archivo: mediana {statistics.median(sizes):.0f} KB, máximo {max(sizes):.0f} KB.")
    lines.append("")
    lines.append(
        "| Archivo | Cliente | Mods | Frames | Objetos | Parse ms | Juez ms | Replay 300/100/50/X | Simulado | Exacto | Combo replay/sim | osu-replay-judge | UR real | Error medio (IC95) | Nota |"
    )
    lines.append(
        "| :--- | :--- | :--- | ---: | ---: | ---: | ---: | :--- | :--- | :---: | :--- | :--- | ---: | :--- | :--- |"
    )
    for r in rows:
        ref = "/".join(str(r[f"ref_{k}"]) for k in ("300", "100", "50", "miss")) if r["ref_300"] != "" else ""
        sim = "/".join(str(r[f"sim_{k}"]) for k in ("300", "100", "50", "miss")) if r["sim_300"] != "" else ""
        err = ""
        if r["mean_error_ms"] != "":
            err = f"{r['mean_error_ms']} ({r['ci95_low']}, {r['ci95_high']})"
        name = r["file"] if len(r["file"]) <= 60 else r["file"][:57] + "..."
        lines.append(
            f"| {name} | {r['client']} | {r['mods']} | {r['frames']} | {r['objects']} | {r['parse_ms']} | {r['judge_ms']} "
            f"| {ref} | {sim} | {r['match']} | {r['ref_combo']}/{r['sim_combo']} | {r['ext_judge']} | {r['ur_real']} | {err} | {r['note']} |"
        )
    md_path = os.path.join(out_dir, "report.md")
    with open(md_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    return md_path


async def main_async(folders: list[str], out_dir: str) -> int:
    files = []
    for folder in folders:
        if not os.path.isdir(folder):
            print(f"no existe la carpeta: {folder}", file=sys.stderr)
            continue
        files += sorted(os.path.join(folder, n) for n in os.listdir(folder) if n.lower().endswith(".osr"))
    os.makedirs(out_dir, exist_ok=True)
    if not files:
        print("no hay archivos .osr en las carpetas indicadas")
        return 1
    maps = MapSource(os.path.join(out_dir, ".cache"))
    rows = []
    try:
        for i, path in enumerate(files, 1):
            row = await analyze(path, maps)
            rows.append(row)
            print(
                f"[{i}/{len(files)}] {row['client'] or '?':6} {row['match'] or '-':3} {row['file'][:70]} {row['note']}"
            )
    finally:
        await maps.close()
    md = write_reports(rows, out_dir)
    print(f"\nreporte: {md}")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Laboratorio de replays de Dalet (Spec-032, fase 0)")
    ap.add_argument("folders", nargs="+", help="carpetas con archivos .osr")
    ap.add_argument("--out", help="carpeta para report.md/report.csv (por defecto, la primera carpeta)")
    args = ap.parse_args(argv)
    return asyncio.run(main_async(args.folders, args.out or args.folders[0]))


if __name__ == "__main__":
    raise SystemExit(main())
