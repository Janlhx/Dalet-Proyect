"""Gráficos de pp y de progreso (matplotlib) (Spec-034 fase 2: OsuPresenter partido en mixins)."""

import io
from datetime import datetime

import discord
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.colors import LinearSegmentedColormap

from ui.locales import t


class OsuCharts:
    @staticmethod
    def generate_pp_chart(username: str, scores: list, lang: str = "en") -> discord.File | None:
        """Genera un gráfico de barras de distribución de PP ajustado dinámicamente al rango real para acentuar la diferencia entre plays."""
        try:
            pp_values = [s.get("pp", 0) for s in scores if s.get("pp")]
            if not pp_values:
                return None

            indices = np.arange(1, len(pp_values) + 1)
            min_pp = float(min(pp_values))
            max_pp = float(max(pp_values))
            pp_range = max_pp - min_pp

            # Gradiente Dalet carmesí profundo a vino
            dalet_crimson = LinearSegmentedColormap.from_list(
                'dalet_crimson', ['#d96b82', '#b3475c', '#802637', '#4a121c']
            )
            colors = dalet_crimson(np.linspace(0.0, 1.0, len(pp_values)))

            # Resaltar top 5 con acentos de rosa suave en sintonía con las jugadas principales
            if len(colors) >= 5:
                accent_shades = [
                    [0.97, 0.72, 0.78, 1.0],
                    [0.95, 0.65, 0.72, 1.0],
                    [0.93, 0.58, 0.66, 1.0],
                    [0.90, 0.52, 0.60, 1.0],
                    [0.87, 0.46, 0.55, 1.0],
                ]
                colors[:5] = accent_shades

            fig, ax = plt.subplots(figsize=(10, 4.2))
            fig.patch.set_facecolor("#131315")  # Dark Matte Dalet
            ax.set_facecolor("#101012")

            # Escalado dinámico ajustado al rango real (elimina el "zoom out" plano y acentúa caídas)
            if len(pp_values) >= 5 and pp_range >= 15:
                y_min = max(0.0, min_pp - pp_range * 0.10)
                y_max = max_pp + pp_range * 0.10
            elif len(pp_values) >= 5:
                y_min = max(0.0, min_pp - 15.0)
                y_max = max_pp + 15.0
            else:
                y_min = 0.0
                y_max = max_pp * 1.08
            ax.set_ylim(bottom=y_min, top=y_max)

            # Barras individuales limpias
            ax.bar(indices, pp_values, color=colors, width=0.72, zorder=3)

            # Línea de contorno escalonada (ax.step) para hacer resaltar cada escalón, caída y plateau
            ax.step(indices, pp_values, where="mid", color="#f7c1cb", linewidth=1.4, alpha=0.9, zorder=4)

            # Puntos luminosos en el top 5
            top_n = min(5, len(pp_values))
            ax.scatter(
                indices[:top_n], pp_values[:top_n], color="#ffffff", s=16, zorder=5, edgecolors="#f7c1cb", linewidth=1.2
            )

            # Badge estadístico en la esquina superior derecha
            median_pp = float(np.median(pp_values))
            summary_txt = t(
                "osu.chart_summary",
                lang,
                top1=max_pp,
                median=median_pp,
                last_idx=len(pp_values),
                min_pp=min_pp,
                delta=pp_range,
            )
            ax.text(
                0.98,
                0.92,
                summary_txt,
                transform=ax.transAxes,
                fontsize=8.5,
                color="#e4d8dc",
                horizontalalignment="right",
                bbox=dict(boxstyle="round,pad=0.4", facecolor="#1e171b", edgecolor="#3d2731", alpha=0.85),
            )

            lbl_x = t("osu.chart_rank", lang)
            lbl_title = t("osu.chart_title", lang, username=username)

            ax.set_xlabel(lbl_x, color="#a89ca2", fontsize=9)
            ax.set_ylabel("PP", color="#a89ca2", fontsize=9)
            ax.set_title(lbl_title, color="white", fontsize=12, pad=12, fontweight="bold")
            ax.tick_params(colors="#8c8087", labelsize=8)
            ax.spines[:].set_color("#2a1f24")
            ax.grid(axis="y", color="#2a1f24", alpha=0.5, linestyle=":", zorder=1)

            plt.tight_layout()

            buf = io.BytesIO()
            plt.savefig(buf, format="png", dpi=120, bbox_inches="tight")
            plt.close(fig)
            buf.seek(0)
            return discord.File(buf, filename="pp_distribution.png")

        except Exception:
            return None

    @staticmethod
    def generate_progress_chart(username: str, history: list, lang: str = "en") -> discord.File | None:
        """Genera un gráfico de progreso de PP a lo largo del tiempo con estética Dalet."""
        try:
            # history viene ordenado DESC (el más reciente primero); invertimos a cronológico (más antiguo primero)
            history_chron = list(reversed(history))
            dates, pp_vals = [], []
            for h in history_chron:
                ts = h.get("recorded_at") or h.get("log_date") or ""
                pp = h.get("pp", 0)
                if ts:
                    try:
                        if hasattr(ts, "year"):
                            dates.append(ts)
                        else:
                            dates.append(datetime.fromisoformat(str(ts).replace("Z", "+00:00")[:19]))
                        pp_vals.append(float(pp))
                    except Exception:
                        continue

            if len(dates) < 2:
                return None

            fig, ax = plt.subplots(figsize=(10, 4.2))
            fig.patch.set_facecolor("#131315")
            ax.set_facecolor("#101012")

            min_pp, max_pp = min(pp_vals), max(pp_vals)
            pp_range = max_pp - min_pp
            if pp_range >= 10:
                ax.set_ylim(bottom=max(0.0, min_pp - pp_range * 0.15), top=max_pp + pp_range * 0.15)
            else:
                ax.set_ylim(bottom=max(0.0, min_pp - 10.0), top=max_pp + 10.0)

            # Sombra y línea Dalet carmesí
            ax.fill_between(dates, pp_vals, alpha=0.18, color="#d96b82")
            ax.plot(dates, pp_vals, color="#d96b82", linewidth=2.2, zorder=5)
            ax.scatter(dates, pp_vals, color="#f7c1cb", s=32, zorder=6, edgecolors="#101012", linewidth=1.0)

            # Tendencia lineal si hay >= 3 puntos en timestamps distintos
            if len(dates) >= 3:
                x_num = mdates.date2num(dates)
                if len(set(x_num)) >= 2:
                    z = np.polyfit(x_num, pp_vals, 1)
                    p = np.poly1d(z)
                    x_smooth = np.linspace(x_num[0], x_num[-1], 200)
                    ax.plot(
                        mdates.num2date(x_smooth),
                        p(x_smooth),
                        color="#2cb67d",
                        linewidth=1.2,
                        linestyle="--",
                        alpha=0.7,
                        zorder=4,
                    )

            ax.xaxis.set_major_formatter(mdates.DateFormatter("%d/%m"))
            ax.xaxis.set_major_locator(mdates.AutoDateLocator())
            plt.xticks(rotation=25, fontsize=8)

            title_txt = (
                f"Progreso PP — {username}" if (lang or "en").lower().startswith("es") else f"PP Progress — {username}"
            )
            ax.set_ylabel("PP", color="#a89ca2", fontsize=9)
            ax.set_title(title_txt, color="white", fontsize=12, pad=12, fontweight="bold")
            ax.tick_params(colors="#8c8087", labelsize=8)
            ax.spines[:].set_color("#2a1f24")
            ax.grid(color="#2a1f24", alpha=0.45, zorder=1, linestyle=":")

            plt.tight_layout()
            buf = io.BytesIO()
            plt.savefig(buf, format="png", dpi=120, bbox_inches="tight")
            plt.close(fig)
            buf.seek(0)
            return discord.File(buf, filename="progress.png")
        except Exception:
            return None
