# Laboratorio de replays (Spec-032, fase 0)

Herramienta de desarrollo para decidir con datos qué motor usará el coach de replays. **El bot no la carga**
y no corre en Render.

## Qué hace

Por cada `.osr` de las carpetas que le pases:

1. **Lo lee de forma segura** (`osr.py`): recorre el archivo a mano, descomprime el LZMA con un límite de
   30 MB (contra bombas de compresión) y lee el bloque extra de lazer (versión `>= 30000001`, JSON con los
   mods, la velocidad exacta y las estadísticas). `osrparse` valida la cabecera.
2. **Busca el mapa por MD5** en la API v2 (`/beatmaps/lookup?checksum=`) con el mismo `OsuService` del bot
   y las credenciales de tu `.env`, baja el `.osu` y **comprueba que el MD5 coincide**. Los `.osu` quedan en
   `<salida>/.cache/` para no bajarlos otra vez.
3. **Juzga**: los replays de lazer (sin Classic) con el juez mínimo (`judge.py`: círculos y cabezas de slider,
   ventanas con OD/HR/EZ, DT/HT, volteo de HR, apilado, notelock). Los de stable (o lazer con CL) con el juez de
   stable (`judge_stable.py`): ticks, repeticiones y cola de cada slider, follow circle de 2.4×, nota por
   proporción de partes tocadas, slider breaks, combo máximo, notelock de stable y vueltas de spinner.
4. **Compara** los 300/100/50/miss simulados con los del replay (en lazer, con las estadísticas del bloque
   extra) y calcula UR en tiempo real, error medio e intervalo de confianza del 95%.
5. Escribe `report.md` y `report.csv` en la carpeta de salida.

Opcional: si la variable `REPLAY_JUDGE_BIN` apunta a un binario de
[osu-replay-judge](https://github.com/Ohdmire/osu-replay-judge), también lo corre
(`<mapa.osu> <replay.osr> --mode classic|lazer --json`), compara sus conteos con la cabecera y suma una fila
por cliente a la tabla del reporte. Probado con la versión 0.3.6 (lee `counts`, no `replay_header`, que es la cabecera).

## Cómo usarlo

```powershell
pip install -r requirements-dev.txt
python -m tools.replay_lab.run C:\Users\juans\Documents\Dalet-replays
```

Varias carpetas y otra salida (las carpetas de osu! solo se leen, el reporte va a la salida):

```powershell
python -m tools.replay_lab.run "$env:LOCALAPPDATA\osu!\Replays" "$env:APPDATA\osu\exports" --out C:\Users\juans\Documents\Dalet-replays
```

## Reglas

- Los replays viven **fuera del repo** (`C:\Users\juans\Documents\Dalet-replays`). `*.osr` está en
  `.gitignore`. Nunca se copian ni se suben a ningún lado.
- `osrparse` es dependencia solo de desarrollo (`requirements-dev.txt`), no del bot.

## Lo que aprendimos en la primera pasada (2026-12-16, 58 replays de jan)

- **lazer:** el juez mínimo cuadra exacto en 43 de 44 jugadas pasadas (98%). Los fallos que no cuadran son
  casi todos *fails*: lazer deja de juzgar en el momento exacto del fail y el juez corta por el último frame.
- **stable:** 0 de 8 exactos, como se esperaba: en stable el 300/100/50 de un slider depende de los ticks y
  la cola, que este juez no simula. Los errores son de unos pocos objetos y el UR sale realista.
- **osrparse 7.0.1 tiene dos problemas** con frames: descarta los frames de relleno `256|-500` sin sumar su
  tiempo (corre todo el replay cientos de ms) y no acepta tiempos con decimales (algunos replays de lazer).
  Por eso los frames los arma `osr.parse_frames` con las reglas de `LegacyScoreDecoder` de lazer.
- Tamaño: mediana 43 KB, máximo 130 KB. Tiempo: p95 por debajo de 0.3 s por replay (parseo + juez) en este PC.

## Juez de stable (2026-12-16)

- stable: de 15.3 a 5.2 objetos de diferencia media con la cabecera; combo máximo exacto en 4 de 8; todavía 0 de 8
  exactos. Las causas probables y la recomendación están en `Dalet-replays/report.md` y en el walkthrough
  (`docs/learning/2026-12-16-spec-032-walkthrough.md`, sección 9).
- Ticks + repeticiones generados = `maximum_statistics` de lazer en todos los mapas (geometría verificada).
