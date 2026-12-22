"""Interface NiceGUI para o simulador de drenagem de panela siderurgica (v0.3.0).

Mantem o nucleo e a CLI de ``simulador_panela_v2.py`` intactos.
Execute com:
    python app.py
Ou em modo janela nativa (Windows 11 / WebView2):
    python app.py --native
"""
from __future__ import annotations

import argparse
import csv
import html
import io
import re
from dataclasses import dataclass
from typing import Any

from nicegui import ui

try:
    from simulador_panela_v2 import (
        ConfigSimulacao,
        GeometriaPanela,
        MetodoIntegracao,
        ParametrosOperacao,
        RequisitosSolverDiametro,
        ResultadoSimulacao,
        ResultadoSolverDiametro,
        curva_sensibilidade_diametro,
        executar_simulacao,
        resolver_diametro_minimo,
        validar_cenario,
        validar_solver_diametro,
    )
except ImportError as exc:
    raise ImportError(
        "Nao foi possivel importar 'simulador_panela_v2.py'. "
        "Deixe app.py na mesma pasta do simulador_panela_v2.py."
    ) from exc

try:
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure
    from matplotlib.patches import Polygon, Rectangle

    TEM_MATPLOTLIB = True
except ImportError:
    TEM_MATPLOTLIB = False

PALETA_CENARIOS = [
    "#1E40AF",
    "#0F766E",
    "#D97706",
    "#DC2626",
    "#7C3AED",
    "#0284C7",
    "#65A30D",
    "#BE185D",
]

MAX_PONTOS_GRAFICO = 500


@dataclass(slots=True)
class CenarioSalvo:
    """Snapshot nomeado de uma simulacao para sobreposicao e comparacao."""

    nome: str
    resultado: ResultadoSimulacao


def _nome_arquivo_seguro(texto: str, padrao: str = "panela") -> str:
    limpo = re.sub(r"[^a-zA-Z0-9_-]+", "_", texto.strip()).strip("_").lower()
    return limpo or padrao


def _fmt_pt(valor: float, casas: int = 2) -> str:
    """Formata numero no padrao brasileiro (ex.: 1.234,56)."""
    s = f"{valor:,.{casas}f}"
    return s.replace(",", "_").replace(".", ",").replace("_", ".")


def gerar_csv_bytes(
    resultado: ResultadoSimulacao,
    separador: str = ";",
    decimal: str = ",",
) -> bytes:
    """Gera o CSV em memoria com BOM UTF-8 (pronto para Excel PT-BR)."""
    if not resultado.serie:
        raise ValueError("Serie vazia; nada para exportar.")

    buffer = io.StringIO()
    colunas = list(resultado.serie[0].to_dict().keys())
    writer = csv.writer(buffer, delimiter=separador, lineterminator="\r\n")
    writer.writerow(colunas)

    for ponto in resultado.serie:
        dados = ponto.to_dict()
        linha = []
        for col in colunas:
            texto = f"{dados[col]:.10g}"
            if decimal != ".":
                texto = texto.replace(".", decimal)
            linha.append(texto)
        writer.writerow(linha)

    return buffer.getvalue().encode("utf-8-sig")


def gerar_svg_corte_panela(
    geometria: GeometriaPanela,
    nivel_inicial_m: float,
    nivel_final_m: float,
    diametro_furo_mm: float,
    dark: bool = False,
    titulo: str = "Corte esquemático 2D (face quente)",
) -> str:
    """Gera um SVG vetorial limpo do corte longitudinal da panela."""
    w, h_svg = 460, 440
    bg = "#0F172A" if dark else "#FFFFFF"
    fg = "#E2E8F0" if dark else "#0F172A"
    sub = "#94A3B8" if dark else "#475569"
    parede = "#475569" if dark else "#334155"
    refratario = "#334155" if dark else "#CBD5E1"
    vazio = "#1E293B" if dark else "#F8FAFC"
    grade = "#334155" if dark else "#CBD5E1"
    linha_ref = "#38BDF8" if dark else "#0284C7"
    cor_borda = "#10B981" if dark else "#059669"
    cor_heel = "#991B1B" if dark else "#B91C1C"

    d_inf = max(float(geometria.diametro_inferior_m), 0.05)
    d_sup = max(float(geometria.diametro_superior_m), 0.05)
    alt = max(float(geometria.altura_interna_m), 0.05)
    off = max(float(geometria.offset_saida_m), 0.0)
    z0 = max(0.0, min(alt, float(nivel_inicial_m)))
    zf = max(0.0, min(z0, float(nivel_final_m)))
    borda_livre = max(0.0, alt - z0)

    # Area util de desenho (deixa margens para cotas)
    x_centro = 215.0
    topo_alvo = 64.0
    base_alvo = 338.0
    disp_h = base_alvo - topo_alvo
    disp_w = 220.0

    # Escala unica preservando proporcao fisica real
    d_max = max(d_inf, d_sup)
    alt_total = alt + min(off, alt * 0.45)
    escala = min(disp_w / d_max, disp_h / max(alt_total, 0.1))

    y_fundo = topo_alvo + alt * escala
    y_topo = y_fundo - alt * escala
    y_off_vis = y_fundo + min(off, alt * 0.45) * escala

    def meia_largura(z: float) -> float:
        d_z = d_inf + (d_sup - d_inf) * (z / alt)
        return 0.5 * d_z * escala

    rx_inf = meia_largura(0.0)
    rx_sup = meia_largura(alt)
    rx_z0 = meia_largura(z0)
    rx_zf = meia_largura(zf)
    y_z0 = y_fundo - z0 * escala
    y_zf = y_fundo - zf * escala

    esp = 12.0  # espessura visual do revestimento (esquematica)
    furo_px = max(8.0, min(rx_inf * 0.7, (diametro_furo_mm / 1000.0) * escala))

    # Poligono interno (cavidade)
    pts_cavidade = (
        f"{x_centro - rx_sup:.1f},{y_topo:.1f} "
        f"{x_centro + rx_sup:.1f},{y_topo:.1f} "
        f"{x_centro + rx_inf:.1f},{y_fundo:.1f} "
        f"{x_centro - rx_inf:.1f},{y_fundo:.1f}"
    )

    # Poligono externo (casca/refratario esquematico)
    pts_parede = (
        f"{x_centro - rx_sup - esp:.1f},{y_topo:.1f} "
        f"{x_centro + rx_sup + esp:.1f},{y_topo:.1f} "
        f"{x_centro + rx_inf + esp:.1f},{y_fundo + esp:.1f} "
        f"{x_centro - rx_inf - esp:.1f},{y_fundo + esp:.1f}"
    )

    # Poligono do banho util (zf -> z0)
    pts_aco = (
        f"{x_centro - rx_z0:.1f},{y_z0:.1f} "
        f"{x_centro + rx_z0:.1f},{y_z0:.1f} "
        f"{x_centro + rx_zf:.1f},{y_zf:.1f} "
        f"{x_centro - rx_zf:.1f},{y_zf:.1f}"
    )

    bloco_heel = ""
    if zf > 0.0:
        pts_heel = (
            f"{x_centro - rx_zf:.1f},{y_zf:.1f} "
            f"{x_centro + rx_zf:.1f},{y_zf:.1f} "
            f"{x_centro + rx_inf:.1f},{y_fundo:.1f} "
            f"{x_centro - rx_inf:.1f},{y_fundo:.1f}"
        )
        bloco_heel = (
            f'<polygon points="{pts_heel}" fill="{cor_heel}" fill-opacity="0.72" />'
            f'<line x1="{x_centro - rx_zf:.1f}" y1="{y_zf:.1f}" '
            f'x2="{x_centro + rx_zf:.1f}" y2="{y_zf:.1f}" '
            f'stroke="#FEE2E2" stroke-width="1.2" stroke-dasharray="4,3" />'
        )

    # Linha de plano hidraulico de referencia (offset)
    bloco_offset = ""
    x_cota_esq = x_centro - max(rx_inf, rx_sup) - esp - 24.0
    if off > 0.0:
        bloco_offset = (
            f'<rect x="{x_centro - furo_px / 2:.1f}" y="{y_fundo:.1f}" '
            f'width="{furo_px:.1f}" height="{max(esp, y_off_vis - y_fundo):.1f}" '
            f'fill="#F59E0B" fill-opacity="0.88" />'
            f'<line x1="{x_centro - rx_inf - 20:.1f}" y1="{y_off_vis:.1f}" '
            f'x2="{x_centro + rx_inf + 42:.1f}" y2="{y_off_vis:.1f}" '
            f'stroke="{linha_ref}" stroke-width="1.4" stroke-dasharray="6,4" />'
            f'<text x="{x_centro + rx_inf + 46:.1f}" y="{y_off_vis + 4:.1f}" '
            f'font-size="10.5" fill="{linha_ref}" font-family="Segoe UI, Arial, sans-serif">'
            f'Ref. hidráulica</text>'
            f'<line x1="{x_cota_esq + 8:.1f}" y1="{y_fundo:.1f}" '
            f'x2="{x_cota_esq + 8:.1f}" y2="{y_off_vis:.1f}" '
            f'stroke="{linha_ref}" stroke-width="1.2" />'
            f'<text x="{x_cota_esq + 3:.1f}" y="{0.5 * (y_fundo + y_off_vis) + 3.5:.1f}" '
            f'text-anchor="end" font-size="10.5" fill="{linha_ref}" '
            f'font-family="Segoe UI, Arial, sans-serif">e={_fmt_pt(off, 2)} m</text>'
        )
    else:
        bloco_offset = (
            f'<rect x="{x_centro - furo_px / 2:.1f}" y="{y_fundo:.1f}" '
            f'width="{furo_px:.1f}" height="{esp:.1f}" '
            f'fill="#F59E0B" fill-opacity="0.88" />'
        )

    # Cotas laterais direitas (z0, zf, borda livre)
    x_dir = x_centro + max(rx_inf, rx_sup) + esp + 14.0
    nota_furo = (
        f'Ø furo = {_fmt_pt(diametro_furo_mm, 0)} mm (escala ampliada p/ visualização)'
        if (diametro_furo_mm / 1000.0) * escala < 8.0
        else f'Ø furo = {_fmt_pt(diametro_furo_mm, 0)} mm'
    )

    label_borda = ""
    if borda_livre > 0.01:
        y_bl = 0.5 * (y_topo + y_z0)
        label_borda = (
            f'<line x1="{x_dir:.1f}" y1="{y_topo:.1f}" x2="{x_dir:.1f}" y2="{y_z0:.1f}" '
            f'stroke="{cor_borda}" stroke-width="1.4" />'
            f'<line x1="{x_dir - 4:.1f}" y1="{y_topo:.1f}" x2="{x_dir + 4:.1f}" y2="{y_topo:.1f}" '
            f'stroke="{cor_borda}" stroke-width="1.2" />'
            f'<line x1="{x_dir - 4:.1f}" y1="{y_z0:.1f}" x2="{x_dir + 4:.1f}" y2="{y_z0:.1f}" '
            f'stroke="{cor_borda}" stroke-width="1.2" />'
            f'<text x="{x_dir + 8:.1f}" y="{y_bl + 4:.1f}" font-size="10.5" '
            f'fill="{cor_borda}" font-family="Segoe UI, Arial, sans-serif">'
            f'BL={_fmt_pt(borda_livre, 2)} m</text>'
        )

    label_z0 = (
        f'<text x="{x_dir + 8:.1f}" y="{y_z0 + 13:.1f}" font-size="10.5" '
        f'fill="#D97706" font-weight="600" font-family="Segoe UI, Arial, sans-serif">'
        f'z₀={_fmt_pt(z0, 2)} m</text>'
    )
    label_zf = ""
    if zf > 0.0:
        label_zf = (
            f'<text x="{x_dir + 8:.1f}" y="{y_zf + 4:.1f}" font-size="10.5" '
            f'fill="{cor_heel}" font-weight="600" font-family="Segoe UI, Arial, sans-serif">'
            f'zf={_fmt_pt(zf, 2)} m</text>'
        )

    y_cota_sup = y_topo - 18.0
    y_cota_inf = y_fundo + esp + 22.0
    # Se offset ocupar o espaco inferior, empurra rotulo de D_inf um pouco abaixo
    if off > 0.0 and y_off_vis + 18.0 > y_cota_inf:
        y_nota_rodape = h_svg - 16.0
    else:
        y_nota_rodape = h_svg - 18.0

    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h_svg}" width="100%" style="max-height:440px;display:block;border-radius:10px;background:{bg};">
  <defs>
    <linearGradient id="acoGrad" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="#F59E0B" stop-opacity="0.92" />
      <stop offset="55%" stop-color="#EA580C" stop-opacity="0.90" />
      <stop offset="100%" stop-color="#DC2626" stop-opacity="0.92" />
    </linearGradient>
    <pattern id="hachRef" width="8" height="8" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
      <rect width="8" height="8" fill="{refratario}" />
      <line x1="0" y1="0" x2="0" y2="8" stroke="{parede}" stroke-width="1.2" stroke-opacity="0.35" />
    </pattern>
  </defs>

  <text x="{w / 2:.1f}" y="22" text-anchor="middle" font-size="13" font-weight="600"
        fill="{fg}" font-family="Segoe UI, Arial, sans-serif">{html.escape(titulo)}</text>

  <!-- Parede refrataria esquematica -->
  <polygon points="{pts_parede}" fill="url(#hachRef)" stroke="{parede}" stroke-width="1.8" />
  <!-- Cavidade interna -->
  <polygon points="{pts_cavidade}" fill="{vazio}" stroke="{parede}" stroke-width="1.4" />
  <!-- Aco liquido drenavel -->
  <polygon points="{pts_aco}" fill="url(#acoGrad)" />
  <line x1="{x_centro - rx_z0:.1f}" y1="{y_z0:.1f}" x2="{x_centro + rx_z0:.1f}" y2="{y_z0:.1f}"
        stroke="#FEF3C7" stroke-width="1.8" />
  <!-- Pe residual (heel) -->
  {bloco_heel}
  <!-- Bocal/furo e linha de referencia -->
  <rect x="{x_centro - furo_px / 2:.1f}" y="{y_fundo - 1.5:.1f}" width="{furo_px:.1f}" height="3"
        fill="#F59E0B" />
  {bloco_offset}

  <!-- Eixo de simetria -->
  <line x1="{x_centro:.1f}" y1="{y_topo - 8:.1f}" x2="{x_centro:.1f}" y2="{max(y_fundo + esp, y_off_vis) + 8:.1f}"
        stroke="{grade}" stroke-width="1" stroke-dasharray="7,4,2,4" />

  <!-- Cota D_superior -->
  <line x1="{x_centro - rx_sup:.1f}" y1="{y_cota_sup:.1f}" x2="{x_centro + rx_sup:.1f}" y2="{y_cota_sup:.1f}"
        stroke="{sub}" stroke-width="1.2" />
  <line x1="{x_centro - rx_sup:.1f}" y1="{y_cota_sup - 4:.1f}" x2="{x_centro - rx_sup:.1f}" y2="{y_topo - 2:.1f}"
        stroke="{grade}" stroke-width="1" />
  <line x1="{x_centro + rx_sup:.1f}" y1="{y_cota_sup - 4:.1f}" x2="{x_centro + rx_sup:.1f}" y2="{y_topo - 2:.1f}"
        stroke="{grade}" stroke-width="1" />
  <text x="{x_centro:.1f}" y="{y_cota_sup - 5:.1f}" text-anchor="middle" font-size="11" font-weight="600"
        fill="{fg}" font-family="Segoe UI, Arial, sans-serif">D_sup = {_fmt_pt(d_sup, 2)} m</text>

  <!-- Cota H interna (esquerda) -->
  <line x1="{x_cota_esq:.1f}" y1="{y_topo:.1f}" x2="{x_cota_esq:.1f}" y2="{y_fundo:.1f}"
        stroke="{sub}" stroke-width="1.2" />
  <line x1="{x_cota_esq - 4:.1f}" y1="{y_topo:.1f}" x2="{x_centro - rx_sup - esp:.1f}" y2="{y_topo:.1f}"
        stroke="{grade}" stroke-width="1" stroke-dasharray="2,2" />
  <line x1="{x_cota_esq - 4:.1f}" y1="{y_fundo:.1f}" x2="{x_centro - rx_inf - esp:.1f}" y2="{y_fundo:.1f}"
        stroke="{grade}" stroke-width="1" stroke-dasharray="2,2" />
  <text x="{x_cota_esq - 6:.1f}" y="{0.5 * (y_topo + y_fundo) + 4:.1f}" text-anchor="end"
        font-size="11" font-weight="600" fill="{fg}" font-family="Segoe UI, Arial, sans-serif">
        H={_fmt_pt(alt, 2)} m</text>

  <!-- Cota D_inferior -->
  <line x1="{x_centro - rx_inf:.1f}" y1="{y_cota_inf:.1f}" x2="{x_centro + rx_inf:.1f}" y2="{y_cota_inf:.1f}"
        stroke="{sub}" stroke-width="1.2" />
  <text x="{x_centro:.1f}" y="{y_cota_inf + 13:.1f}" text-anchor="middle" font-size="11" font-weight="600"
        fill="{fg}" font-family="Segoe UI, Arial, sans-serif">D_inf = {_fmt_pt(d_inf, 2)} m</text>

  <!-- Cotas lado direito -->
  {label_borda}
  {label_z0}
  {label_zf}

  <!-- Legenda inferior -->
  <rect x="20" y="{y_nota_rodape - 13:.1f}" width="11" height="9" rx="2" fill="url(#acoGrad)" />
  <text x="35" y="{y_nota_rodape - 5:.1f}" font-size="10" fill="{sub}" font-family="Segoe UI, Arial, sans-serif">Aço drenável</text>
  <rect x="115" y="{y_nota_rodape - 13:.1f}" width="11" height="9" rx="2" fill="{cor_heel}" fill-opacity="0.72" />
  <text x="130" y="{y_nota_rodape - 5:.1f}" font-size="10" fill="{sub}" font-family="Segoe UI, Arial, sans-serif">Heel/residual</text>
  <rect x="210" y="{y_nota_rodape - 13:.1f}" width="11" height="9" rx="2" fill="url(#hachRef)" stroke="{parede}" stroke-width="0.6" />
  <text x="225" y="{y_nota_rodape - 5:.1f}" font-size="10" fill="{sub}" font-family="Segoe UI, Arial, sans-serif">Refratário (esquema)</text>
  <text x="{w / 2:.1f}" y="{h_svg - 4:.1f}" text-anchor="middle" font-size="9.5" fill="{sub}"
        font-family="Segoe UI, Arial, sans-serif">{html.escape(nota_furo)}</text>
</svg>"""
    return svg


def opcoes_echart_vazao(
    resultado: ResultadoSimulacao,
    dark: bool = False,
    max_pontos: int = MAX_PONTOS_GRAFICO,
) -> dict[str, Any]:
    """Configuracao Apache ECharts para Vazão (t/min) vs Tempo (min)."""
    pontos = resultado.reamostrar(max_pontos)
    fg = "#E2E8F0" if dark else "#1E293B"
    sub = "#94A3B8" if dark else "#64748B"
    bg = "#0F172A" if dark else "#FFFFFF"
    grid_line = "#334155" if dark else "#E2E8F0"

    dados = [[round(p.tempo_s / 60.0, 4), round(p.vazao_t_min, 4)] for p in pontos]

    return {
        "backgroundColor": bg,
        "animationDuration": 250,
        "title": {
            "text": "Vazão mássica ao longo da drenagem",
            "left": "center",
            "textStyle": {"color": fg, "fontSize": 14, "fontWeight": 600},
        },
        "tooltip": {"trigger": "axis", ":valueFormatter": "(v) => v == null ? '-' : Number(v).toFixed(3) + ' t/min'"},
        "toolbox": {
            "right": 14,
            "feature": {
                "dataZoom": {"yAxisIndex": "none", "title": {"zoom": "Zoom", "back": "Resetar"}},
                "saveAsImage": {
                    "type": "png",
                    "pixelRatio": 2,
                    "backgroundColor": bg,
                    "name": "vazao_drenagem",
                    "title": "Salvar PNG",
                },
            },
        },
        "grid": {"left": 60, "right": 26, "top": 54, "bottom": 48},
        "xAxis": {
            "type": "value",
            "name": "Tempo (min)",
            "nameLocation": "middle",
            "nameGap": 28,
            "nameTextStyle": {"color": sub},
            "axisLabel": {"color": sub},
            "splitLine": {"lineStyle": {"color": grid_line}},
        },
        "yAxis": {
            "type": "value",
            "name": "Vazão (t/min)",
            "nameTextStyle": {"color": sub},
            "axisLabel": {"color": sub},
            "splitLine": {"lineStyle": {"color": grid_line}},
            "scale": True,
        },
        "series": [
            {
                "name": "Vazão (t/min)",
                "type": "line",
                "showSymbol": False,
                "smooth": True,
                "lineStyle": {"width": 2.8, "color": "#EA580C"},
                "itemStyle": {"color": "#EA580C"},
                "areaStyle": {"color": "rgba(234, 88, 12, 0.14)"},
                "data": dados,
            }
        ],
    }


def opcoes_echart_vazao_nivel(
    resultado: ResultadoSimulacao,
    dark: bool = False,
    inverter_x: bool = False,
    max_pontos: int = MAX_PONTOS_GRAFICO,
) -> dict[str, Any]:
    """Configuracao Apache ECharts para Vazão (t/min) vs Nível da panela (m)."""
    pontos = resultado.reamostrar(max_pontos)
    fg = "#E2E8F0" if dark else "#1E293B"
    sub = "#94A3B8" if dark else "#64748B"
    bg = "#0F172A" if dark else "#FFFFFF"
    grid_line = "#334155" if dark else "#E2E8F0"
    cor = "#A78BFA" if dark else "#7C3AED"
    cor_area = "rgba(167, 139, 250, 0.16)" if dark else "rgba(124, 58, 237, 0.13)"

    # Ordena por nivel crescente para tooltip/zoom estaveis no ECharts (inverse inverte a exibicao)
    dados = [
        [round(p.nivel_m, 4), round(p.vazao_t_min, 4)]
        for p in sorted(pontos, key=lambda pt: pt.nivel_m)
    ]
    r = resultado.resumo
    subtitulo = (
        "Sentido do esvaziamento: z₀ → zf (esquerda → direita)"
        if inverter_x
        else "Sentido do esvaziamento: z₀ → zf (direita → esquerda)"
    )

    return {
        "backgroundColor": bg,
        "animationDuration": 250,
        "title": {
            "text": "Vazão mássica vs Nível da panela",
            "subtext": subtitulo,
            "left": "center",
            "textStyle": {"color": fg, "fontSize": 14, "fontWeight": 600},
            "subtextStyle": {"color": sub, "fontSize": 11},
        },
        "tooltip": {
            "trigger": "axis",
            ":valueFormatter": "(v) => v == null ? '-' : Number(v).toFixed(3) + ' t/min'",
        },
        "toolbox": {
            "right": 14,
            "feature": {
                "dataZoom": {"yAxisIndex": "none", "title": {"zoom": "Zoom", "back": "Resetar"}},
                "saveAsImage": {
                    "type": "png",
                    "pixelRatio": 2,
                    "backgroundColor": bg,
                    "name": "vazao_vs_nivel_panela",
                    "title": "Salvar PNG",
                },
            },
        },
        "grid": {"left": 64, "right": 42, "top": 64, "bottom": 48},
        "xAxis": {
            "type": "value",
            "name": "Nível da panela (m)",
            "nameLocation": "middle",
            "nameGap": 28,
            "min": 0,
            "inverse": inverter_x,
            "nameTextStyle": {"color": sub},
            "axisLabel": {"color": sub},
            "splitLine": {"lineStyle": {"color": grid_line}},
        },
        "yAxis": {
            "type": "value",
            "name": "Vazão (t/min)",
            "min": 0,
            "nameTextStyle": {"color": sub},
            "axisLabel": {"color": sub},
            "splitLine": {"lineStyle": {"color": grid_line}},
        },
        "series": [
            {
                "name": "Vazão (t/min)",
                "type": "line",
                "showSymbol": False,
                "smooth": True,
                "lineStyle": {"width": 2.8, "color": cor},
                "itemStyle": {"color": cor},
                "areaStyle": {"color": cor_area},
                "data": dados,
                "markPoint": {
                    "symbol": "circle",
                    "symbolSize": 9,
                    "label": {
                        "show": True,
                        "formatter": "{b}",
                        "position": "top",
                        "distance": 6,
                        "color": fg,
                        "fontSize": 10,
                    },
                    "data": [
                        {
                            "name": f"z₀={_fmt_pt(r.nivel_inicial_m, 2)} m",
                            "coord": [round(r.nivel_inicial_m, 4), round(r.vazao_inicial_t_min, 4)],
                            "label": {"position": "top", "align": "left" if inverter_x else "right"},
                        },
                        {
                            "name": f"zf={_fmt_pt(r.nivel_final_m, 2)} m",
                            "coord": [round(r.nivel_final_m, 4), round(r.vazao_final_t_min, 4)],
                            "label": {"position": "top", "align": "right" if inverter_x else "left"},
                        },
                    ],
                },
            }
        ],
    }


def opcoes_echart_nivel_massa(
    resultado: ResultadoSimulacao,
    dark: bool = False,
    max_pontos: int = MAX_PONTOS_GRAFICO,
) -> dict[str, Any]:
    """Configuracao Apache ECharts de eixo duplo: Nível (m) e Massa restante (t)."""
    pontos = resultado.reamostrar(max_pontos)
    fg = "#E2E8F0" if dark else "#1E293B"
    sub = "#94A3B8" if dark else "#64748B"
    bg = "#0F172A" if dark else "#FFFFFF"
    grid_line = "#334155" if dark else "#E2E8F0"

    dados_nivel = [[round(p.tempo_s / 60.0, 4), round(p.nivel_m, 4)] for p in pontos]
    dados_massa = [[round(p.tempo_s / 60.0, 4), round(p.massa_restante_t, 3)] for p in pontos]

    return {
        "backgroundColor": bg,
        "animationDuration": 250,
        "title": {
            "text": "Nível de aço e massa restante",
            "left": "center",
            "textStyle": {"color": fg, "fontSize": 14, "fontWeight": 600},
        },
        "tooltip": {"trigger": "axis"},
        "legend": {
            "top": 26,
            "textStyle": {"color": sub},
            "data": ["Nível (m)", "Massa (t)"],
        },
        "toolbox": {
            "right": 14,
            "feature": {
                "dataZoom": {"yAxisIndex": "none", "title": {"zoom": "Zoom", "back": "Resetar"}},
                "saveAsImage": {
                    "type": "png",
                    "pixelRatio": 2,
                    "backgroundColor": bg,
                    "name": "nivel_massa_drenagem",
                    "title": "Salvar PNG",
                },
            },
        },
        "grid": {"left": 60, "right": 60, "top": 64, "bottom": 48},
        "xAxis": {
            "type": "value",
            "name": "Tempo (min)",
            "nameLocation": "middle",
            "nameGap": 28,
            "nameTextStyle": {"color": sub},
            "axisLabel": {"color": sub},
            "splitLine": {"lineStyle": {"color": grid_line}},
        },
        "yAxis": [
            {
                "type": "value",
                "name": "Nível (m)",
                "nameTextStyle": {"color": "#1E40AF" if not dark else "#60A5FA"},
                "axisLabel": {"color": sub},
                "splitLine": {"lineStyle": {"color": grid_line}},
            },
            {
                "type": "value",
                "name": "Massa (t)",
                "nameTextStyle": {"color": "#0F766E" if not dark else "#2DD4BF"},
                "axisLabel": {"color": sub},
                "splitLine": {"show": False},
            },
        ],
        "series": [
            {
                "name": "Nível (m)",
                "type": "line",
                "yAxisIndex": 0,
                "showSymbol": False,
                "smooth": True,
                "lineStyle": {"width": 2.6, "color": "#1E40AF" if not dark else "#60A5FA"},
                "itemStyle": {"color": "#1E40AF" if not dark else "#60A5FA"},
                "data": dados_nivel,
            },
            {
                "name": "Massa (t)",
                "type": "line",
                "yAxisIndex": 1,
                "showSymbol": False,
                "smooth": True,
                "lineStyle": {
                    "width": 2.4,
                    "type": "dashed",
                    "color": "#0F766E" if not dark else "#2DD4BF",
                },
                "itemStyle": {"color": "#0F766E" if not dark else "#2DD4BF"},
                "data": dados_massa,
            },
        ],
    }


def opcoes_echart_comparacao(
    cenarios: list[CenarioSalvo],
    metrica: str = "vazao",
    dark: bool = False,
    inverter_x: bool = False,
) -> dict[str, Any]:
    """Configuracao ECharts sobrepondo cenarios salvos (tempo ou nivel)."""
    fg = "#E2E8F0" if dark else "#1E293B"
    sub = "#94A3B8" if dark else "#64748B"
    bg = "#0F172A" if dark else "#FFFFFF"
    grid_line = "#334155" if dark else "#E2E8F0"

    por_nivel = metrica == "vazao_nivel"
    subtitulo = ""
    if metrica == "vazao":
        titulo = "Comparação de vazão (t/min) vs Tempo"
        x_label = "Tempo (min)"
        y_label = "Vazão (t/min)"
        nome_img = "comparacao_vazao"
    elif metrica == "vazao_nivel":
        titulo = "Comparação de vazão (t/min) vs Nível"
        subtitulo = (
            "Esvaziamento: z₀ → zf (esquerda → direita)"
            if inverter_x
            else "Esvaziamento: z₀ → zf (direita → esquerda)"
        )
        x_label = "Nível da panela (m)"
        y_label = "Vazão (t/min)"
        nome_img = "comparacao_vazao_vs_nivel"
    elif metrica == "massa":
        titulo = "Comparação de massa restante (t) vs Tempo"
        x_label = "Tempo (min)"
        y_label = "Massa (t)"
        nome_img = "comparacao_massa"
    else:
        titulo = "Comparação de nível (m) vs Tempo"
        x_label = "Tempo (min)"
        y_label = "Nível (m)"
        nome_img = "comparacao_nivel"

    series = []
    for idx, cenario in enumerate(cenarios):
        cor = PALETA_CENARIOS[idx % len(PALETA_CENARIOS)]
        pts = cenario.resultado.reamostrar(350)
        if metrica == "vazao":
            data = [[round(p.tempo_s / 60.0, 4), round(p.vazao_t_min, 4)] for p in pts]
        elif metrica == "vazao_nivel":
            data = [
                [round(p.nivel_m, 4), round(p.vazao_t_min, 4)]
                for p in sorted(pts, key=lambda pt: pt.nivel_m)
            ]
        elif metrica == "massa":
            data = [[round(p.tempo_s / 60.0, 4), round(p.massa_restante_t, 3)] for p in pts]
        else:
            data = [[round(p.tempo_s / 60.0, 4), round(p.nivel_m, 4)] for p in pts]

        series.append(
            {
                "name": cenario.nome,
                "type": "line",
                "showSymbol": False,
                "smooth": True,
                "lineStyle": {"width": 2.4, "color": cor},
                "itemStyle": {"color": cor},
                "data": data,
            }
        )

    title_cfg: dict[str, Any] = {
        "text": titulo,
        "left": "center",
        "textStyle": {"color": fg, "fontSize": 14, "fontWeight": 600},
    }
    if subtitulo:
        title_cfg["subtext"] = subtitulo
        title_cfg["subtextStyle"] = {"color": sub, "fontSize": 11}

    tooltip_cfg: dict[str, Any] = {"trigger": "axis"}
    if metrica in ("vazao", "vazao_nivel"):
        tooltip_cfg[":valueFormatter"] = "(v) => v == null ? '-' : Number(v).toFixed(3) + ' t/min'"

    x_axis_cfg: dict[str, Any] = {
        "type": "value",
        "name": x_label,
        "nameLocation": "middle",
        "nameGap": 28,
        "nameTextStyle": {"color": sub},
        "axisLabel": {"color": sub},
        "splitLine": {"lineStyle": {"color": grid_line}},
    }
    if por_nivel:
        x_axis_cfg["min"] = 0
        x_axis_cfg["inverse"] = inverter_x

    y_axis_cfg: dict[str, Any] = {
        "type": "value",
        "name": y_label,
        "nameTextStyle": {"color": sub},
        "axisLabel": {"color": sub},
        "splitLine": {"lineStyle": {"color": grid_line}},
    }
    if por_nivel:
        y_axis_cfg["min"] = 0
    elif metrica == "vazao":
        y_axis_cfg["scale"] = True

    return {
        "backgroundColor": bg,
        "animationDuration": 250,
        "title": title_cfg,
        "tooltip": tooltip_cfg,
        "legend": {
            "top": 42 if subtitulo else 26,
            "type": "scroll",
            "textStyle": {"color": sub},
        },
        "toolbox": {
            "right": 14,
            "feature": {
                "dataZoom": {"yAxisIndex": "none", "title": {"zoom": "Zoom", "back": "Resetar"}},
                "saveAsImage": {
                    "type": "png",
                    "pixelRatio": 2,
                    "backgroundColor": bg,
                    "name": nome_img,
                    "title": "Salvar PNG",
                },
            },
        },
        "grid": {"left": 62, "right": 26, "top": 80 if subtitulo else 64, "bottom": 48},
        "xAxis": x_axis_cfg,
        "yAxis": y_axis_cfg,
        "series": series,
    }

def gerar_relatorio_matplotlib(
    resultado: ResultadoSimulacao,
    nome_cenario: str = "Cenário atual",
    formato: str = "png",
    dpi: int = 300,
    inverter_x_nivel: bool = False,
) -> bytes:
    """Exporta painel 2x3 (Corte 2D + Vazao(t) + Vazao(z) + Nivel(t) + Massa(t) + Resumo)."""
    if not TEM_MATPLOTLIB:
        raise RuntimeError(
            "Biblioteca 'matplotlib' nao instalada. Instale com: pip install matplotlib"
        )

    fmt = formato.lower()
    if fmt not in ("png", "svg", "pdf"):
        raise ValueError("Formato invalido; use 'png', 'svg' ou 'pdf'.")

    geo = resultado.geometria
    op = resultado.operacao
    res = resultado.resumo
    pts = resultado.reamostrar(800)
    tempos_min = [p.tempo_s / 60.0 for p in pts]
    vazoes = [p.vazao_t_min for p in pts]
    niveis = [p.nivel_m for p in pts]
    massas = [p.massa_restante_t for p in pts]

    pts_ord_nivel = sorted(pts, key=lambda pt: pt.nivel_m)
    niveis_ord = [p.nivel_m for p in pts_ord_nivel]
    vazoes_ord = [p.vazao_t_min for p in pts_ord_nivel]

    fig = Figure(figsize=(14.0, 7.6), facecolor="white")
    FigureCanvasAgg(fig)
    axes = fig.subplots(2, 3)
    ax_corte, ax_vazao, ax_vn = axes[0, 0], axes[0, 1], axes[0, 2]
    ax_nivel, ax_massa, ax_kpi = axes[1, 0], axes[1, 1], axes[1, 2]

    # 1) Corte esquematico 2D
    r_inf = geo.diametro_inferior_m / 2.0
    r_sup = geo.diametro_superior_m / 2.0
    alt = geo.altura_interna_m
    off = geo.offset_saida_m
    z0 = res.nivel_inicial_m
    zf = res.nivel_final_m
    r_z0 = geo.raio(z0)
    r_zf = geo.raio(zf)
    esp = max(0.08, max(r_inf, r_sup) * 0.06)

    ax_corte.add_patch(
        Polygon(
            [(-r_sup - esp, alt), (r_sup + esp, alt), (r_inf + esp, -esp), (-r_inf - esp, -esp)],
            closed=True, facecolor="#CBD5E1", edgecolor="#334155", linewidth=1.3, hatch="///",
        )
    )
    ax_corte.add_patch(
        Polygon(
            [(-r_sup, alt), (r_sup, alt), (r_inf, 0.0), (-r_inf, 0.0)],
            closed=True, facecolor="#F8FAFC", edgecolor="#334155", linewidth=1.2,
        )
    )
    ax_corte.add_patch(
        Polygon(
            [(-r_z0, z0), (r_z0, z0), (r_zf, zf), (-r_zf, zf)],
            closed=True, facecolor="#F97316", edgecolor="#C2410C", alpha=0.82, linewidth=1.0,
            label="Aço drenável",
        )
    )
    if zf > 0.0:
        ax_corte.add_patch(
            Polygon(
                [(-r_zf, zf), (r_zf, zf), (r_inf, 0.0), (-r_inf, 0.0)],
                closed=True, facecolor="#B91C1C", alpha=0.72, edgecolor="none",
                label="Heel/residual",
            )
        )
    larg_furo = max(op.diametro_furo_m, max(r_inf, r_sup) * 0.06)
    ax_corte.add_patch(
        Rectangle((-larg_furo / 2.0, -max(esp, off)), larg_furo, max(esp, off), facecolor="#F59E0B")
    )
    if off > 0.0:
        ax_corte.axhline(-off, color="#0284C7", linestyle="--", linewidth=1.1, label=f"Ref. (-{off:.2f} m)")
    ax_corte.axvline(0.0, color="#94A3B8", linestyle="-.", linewidth=0.8)
    ax_corte.set_aspect("equal", adjustable="box")
    marg_x = max(r_inf, r_sup) + esp + 1.05
    ax_corte.set_xlim(-marg_x, marg_x)
    ax_corte.set_ylim(-max(esp, off) - 0.35, alt + 0.45)
    ax_corte.set_title("Corte esquemático 2D (face quente)", fontsize=10.5, fontweight="bold", color="#0F172A")
    ax_corte.set_xlabel("Raio (m)", fontsize=9)
    ax_corte.set_ylabel("Cota (m)", fontsize=9)
    ax_corte.legend(loc="upper right", fontsize=7.5, framealpha=0.92)
    ax_corte.grid(True, linestyle=":", alpha=0.45)

    # 2) Vazao vs Tempo
    ax_vazao.plot(tempos_min, vazoes, color="#EA580C", linewidth=2.2)
    ax_vazao.fill_between(tempos_min, vazoes, color="#EA580C", alpha=0.12)
    ax_vazao.set_title("Vazão mássica vs Tempo", fontsize=10.5, fontweight="bold", color="#0F172A")
    ax_vazao.set_xlabel("Tempo (min)", fontsize=9)
    ax_vazao.set_ylabel("Vazão (t/min)", fontsize=9)
    ax_vazao.grid(True, linestyle=":", alpha=0.5)

    # 3) Vazao vs Nivel da panela
    ax_vn.plot(niveis_ord, vazoes_ord, color="#7C3AED", linewidth=2.2)
    ax_vn.fill_between(niveis_ord, vazoes_ord, color="#7C3AED", alpha=0.12)
    ax_vn.scatter(
        [z0, zf],
        [res.vazao_inicial_t_min, res.vazao_final_t_min],
        color=["#059669", "#B91C1C"],
        s=34,
        zorder=5,
    )
    ha_z0, off_z0 = ("left", 4) if inverter_x_nivel else ("right", -4)
    ha_zf, off_zf = ("right", -4) if inverter_x_nivel else ("left", 4)
    ax_vn.annotate(
        f"z₀={_fmt_pt(z0, 2)} m",
        xy=(z0, res.vazao_inicial_t_min),
        xytext=(off_z0, 8),
        textcoords="offset points",
        ha=ha_z0,
        fontsize=7.5,
        color="#065F46",
        fontweight="bold",
    )
    ax_vn.annotate(
        f"zf={_fmt_pt(zf, 2)} m",
        xy=(zf, res.vazao_final_t_min),
        xytext=(off_zf, 8),
        textcoords="offset points",
        ha=ha_zf,
        fontsize=7.5,
        color="#991B1B",
        fontweight="bold",
    )
    pad_x = max(z0 * 0.04, 0.05)
    ax_vn.set_xlim(left=0.0 - pad_x * 0.35, right=max(z0 + pad_x, 0.1))
    ax_vn.set_ylim(bottom=0.0, top=max(res.vazao_inicial_t_min * 1.18, 0.5))
    if inverter_x_nivel:
        ax_vn.invert_xaxis()
        sentido_lbl = "esvaziamento: z₀ → zf (esq. → dir.)"
    else:
        sentido_lbl = "esvaziamento: z₀ → zf (dir. → esq.)"
    ax_vn.set_title(f"Vazão mássica vs Nível\n({sentido_lbl})", fontsize=10, fontweight="bold", color="#0F172A")
    ax_vn.set_xlabel("Nível da panela (m)", fontsize=9)
    ax_vn.set_ylabel("Vazão (t/min)", fontsize=9)
    ax_vn.grid(True, linestyle=":", alpha=0.5)

    # 4) Nivel vs Tempo
    ax_nivel.plot(tempos_min, niveis, color="#1E40AF", linewidth=2.2)
    if zf > 0.0:
        ax_nivel.axhline(zf, color="#B91C1C", linestyle="--", linewidth=1.0, label=f"Nível final ({zf:.2f} m)")
        ax_nivel.legend(fontsize=8)
    ax_nivel.set_title("Nível de aço vs Tempo", fontsize=10.5, fontweight="bold", color="#0F172A")
    ax_nivel.set_xlabel("Tempo (min)", fontsize=9)
    ax_nivel.set_ylabel("Nível acima do fundo (m)", fontsize=9)
    ax_nivel.grid(True, linestyle=":", alpha=0.5)

    # 5) Massa restante vs Tempo
    ax_massa.plot(tempos_min, massas, color="#0F766E", linewidth=2.2)
    ax_massa.fill_between(tempos_min, massas, color="#0F766E", alpha=0.10)
    ax_massa.set_title("Massa restante vs Tempo", fontsize=10.5, fontweight="bold", color="#0F172A")
    ax_massa.set_xlabel("Tempo (min)", fontsize=9)
    ax_massa.set_ylabel("Massa (t)", fontsize=9)
    ax_massa.grid(True, linestyle=":", alpha=0.5)

    # 6) Cartao de resumo numerico
    ax_kpi.set_axis_off()
    ax_kpi.set_title("Resumo operacional", fontsize=10.5, fontweight="bold", color="#0F172A")
    linhas_kpi = [
        ("Tempo total:", f"{_fmt_pt(res.tempo_total_min, 2)} min ({_fmt_pt(res.tempo_total_s, 1)} s)"),
        ("Método:", f"{res.metodo_utilizado}"),
        ("Massa drenada:", f"{_fmt_pt(res.massa_drenada_t, 2)} t"),
        ("Capacidade geom.:", f"{_fmt_pt(res.capacidade_maxima_t, 1)} t ({_fmt_pt(res.capacidade_maxima_m3, 1)} m³)"),
        ("Vazão inicial (z₀):", f"{_fmt_pt(res.vazao_inicial_t_min, 3)} t/min"),
        ("Vazão final (zf):", f"{_fmt_pt(res.vazao_final_t_min, 3)} t/min"),
        ("Vazão média:", f"{_fmt_pt(res.vazao_media_t_min, 3)} t/min"),
        ("Níveis (z₀ → zf):", f"{_fmt_pt(z0, 2)} → {_fmt_pt(zf, 2)} m"),
        ("Borda livre:", f"{_fmt_pt(res.borda_livre_m, 2)} m"),
        ("Vel. jato (ini → fim):", f"{_fmt_pt(res.velocidade_jato_inicial_m_s, 2)} → {_fmt_pt(res.velocidade_jato_final_m_s, 2)} m/s"),
        ("Razão d/D:", f"{_fmt_pt(res.razao_furo_fundo, 3)}"),
        ("Dif. vs analítico:", f"{res.erro_numerico_vs_analitico_pct:+.4f}%"),
    ]
    ax_kpi.add_patch(
        Rectangle((0.02, 0.03), 0.96, 0.92, transform=ax_kpi.transAxes, facecolor="#F8FAFC", edgecolor="#CBD5E1", linewidth=1.1)
    )
    y_pos = 0.87
    for k, v in linhas_kpi:
        ax_kpi.text(0.06, y_pos, k, transform=ax_kpi.transAxes, fontsize=8.5, fontweight="bold", color="#334155", va="center")
        ax_kpi.text(0.94, y_pos, v, transform=ax_kpi.transAxes, fontsize=8.5, color="#0F172A", ha="right", va="center")
        y_pos -= 0.072

    fig.suptitle(
        f"Drenagem de Panela Troncocônica — {nome_cenario}",
        fontsize=13,
        fontweight="bold",
        color="#0F172A",
        y=0.97,
    )
    rodape = (
        f"D_inf={geo.diametro_inferior_m:.2f} m | D_sup={geo.diametro_superior_m:.2f} m | "
        f"H={geo.altura_interna_m:.2f} m | offset={geo.offset_saida_m:.2f} m | "
        f"Ø furo={op.diametro_furo_mm:.1f} mm | Cd={op.cd:.2f} | ρ={op.densidade_t_m3:.2f} t/m³ | "
        f"Massa drenada={res.massa_drenada_t:.2f} t | Tempo={res.tempo_total_min:.2f} min"
    )
    fig.text(0.5, 0.015, rodape, ha="center", va="bottom", fontsize=8.5, color="#334155")
    fig.tight_layout(rect=[0.0, 0.04, 1.0, 0.94])

    buf = io.BytesIO()
    fig.savefig(buf, format=fmt, dpi=dpi if fmt == "png" else None, facecolor="white")
    return buf.getvalue()


def gerar_comparacao_matplotlib(
    cenarios: list[CenarioSalvo],
    formato: str = "png",
    dpi: int = 300,
    inverter_x_nivel: bool = False,
) -> bytes:
    """Exporta grafico comparativo: Vazao(t), Vazao(z) e Massa restante(t)."""
    if not TEM_MATPLOTLIB:
        raise RuntimeError(
            "Biblioteca 'matplotlib' nao instalada. Instale com: pip install matplotlib"
        )
    if not cenarios:
        raise ValueError("Nenhum cenário salvo para comparação.")

    fmt = formato.lower()
    if fmt not in ("png", "svg", "pdf"):
        raise ValueError("Formato invalido; use 'png', 'svg' ou 'pdf'.")

    fig = Figure(figsize=(14.6, 5.0), facecolor="white")
    FigureCanvasAgg(fig)
    ax1, ax2, ax3 = fig.subplots(1, 3)

    max_z = 0.0
    max_q = 0.0
    for idx, cenario in enumerate(cenarios):
        cor = PALETA_CENARIOS[idx % len(PALETA_CENARIOS)]
        pts = cenario.resultado.reamostrar(600)
        t_min = [p.tempo_s / 60.0 for p in pts]
        pts_z = sorted(pts, key=lambda pt: pt.nivel_m)
        z_ord = [p.nivel_m for p in pts_z]
        q_ord = [p.vazao_t_min for p in pts_z]
        max_z = max(max_z, max(z_ord, default=0.0))
        max_q = max(max_q, max(q_ord, default=0.0))

        ax1.plot(t_min, [p.vazao_t_min for p in pts], color=cor, linewidth=2.0, label=cenario.nome)
        ax2.plot(z_ord, q_ord, color=cor, linewidth=2.0, label=cenario.nome)
        ax3.plot(t_min, [p.massa_restante_t for p in pts], color=cor, linewidth=2.0, label=cenario.nome)

    ax1.set_title("Vazão mássica vs Tempo", fontsize=10.5, fontweight="bold")
    ax1.set_xlabel("Tempo (min)", fontsize=9.5)
    ax1.set_ylabel("Vazão (t/min)", fontsize=9.5)
    ax1.grid(True, linestyle=":", alpha=0.5)
    ax1.legend(fontsize=7.8)

    ax2.set_xlim(left=0.0, right=max(max_z * 1.05, 0.1))
    ax2.set_ylim(bottom=0.0, top=max(max_q * 1.12, 0.5))
    if inverter_x_nivel:
        ax2.invert_xaxis()
        lbl_sent = "z₀ → zf (esq. → dir.)"
    else:
        lbl_sent = "z₀ → zf (dir. → esq.)"
    ax2.set_title(f"Vazão mássica vs Nível\n({lbl_sent})", fontsize=10, fontweight="bold")
    ax2.set_xlabel("Nível da panela (m)", fontsize=9.5)
    ax2.set_ylabel("Vazão (t/min)", fontsize=9.5)
    ax2.grid(True, linestyle=":", alpha=0.5)
    ax2.legend(fontsize=7.8)

    ax3.set_title("Massa restante vs Tempo", fontsize=10.5, fontweight="bold")
    ax3.set_xlabel("Tempo (min)", fontsize=9.5)
    ax3.set_ylabel("Massa (t)", fontsize=9.5)
    ax3.grid(True, linestyle=":", alpha=0.5)
    ax3.legend(fontsize=7.8)

    fig.suptitle("Comparação de Cenários — Drenagem de Panela", fontsize=12.5, fontweight="bold", y=0.98)
    fig.tight_layout(rect=[0.0, 0.0, 1.0, 0.92])

    buf = io.BytesIO()
    fig.savefig(buf, format=fmt, dpi=dpi if fmt == "png" else None, facecolor="white")
    return buf.getvalue()

def _label_dominante(dominante: str) -> str:
    return {
        "enchimento": "Enchimento do distribuidor",
        "vazao_minima": "Vazão mínima no offset/fim",
        "empate": "Empate entre restrições",
    }.get(dominante, dominante)


def opcoes_echart_solver_drenagem(
    rs: ResultadoSolverDiametro,
    dark: bool = False,
    max_pontos: int = MAX_PONTOS_GRAFICO,
) -> dict[str, Any]:
    """Curva de vazao livre (t/min) vs Tempo (min) para o diametro sugerido com throttling."""
    pts = rs.simulacao_sugerida.reamostrar(max_pontos)
    fg = "#E2E8F0" if dark else "#1E293B"
    sub = "#94A3B8" if dark else "#64748B"
    bg = "#0F172A" if dark else "#FFFFFF"
    grid_line = "#334155" if dark else "#E2E8F0"
    cor = "#FB923C" if dark else "#EA580C"

    dados = [[round(p.tempo_s / 60.0, 4), round(p.vazao_t_min, 4)] for p in pts]
    t_ench = round(rs.tempo_enchimento_sugerido_min, 4)
    q_x = round(rs.vazao_apos_enchimento_sugerido_t_min, 4)
    q_min = round(rs.requisitos.vazao_minima_t_min, 4)
    lbl_ref = (
        f"z=0 (offset e={_fmt_pt(rs.geometria.offset_saida_m, 2)} m)"
        if rs.nivel_ref_vazao_min_m == 0.0
        else f"zf={_fmt_pt(rs.nivel_ref_vazao_min_m, 2)} m"
    )
    subtitulo = (
        f"Ø sugerido = {_fmt_pt(rs.diametro_sugerido_mm, 2)} mm | "
        f"Enchimento ({_fmt_pt(rs.requisitos.massa_distribuidor_t, 1)} t) até {_fmt_pt(rs.tempo_enchimento_sugerido_min, 2)} min | "
        f"Q_min em {lbl_ref}"
    )

    mark_lines: list[dict[str, Any]] = [
        {
            "xAxis": t_ench,
            "lineStyle": {"color": "#7C3AED", "type": "dashed", "width": 1.6},
            "label": {
                "formatter": f"Início throttling ({_fmt_pt(rs.tempo_enchimento_sugerido_min, 2)} min)",
                "position": "insideEndTop",
                "color": fg,
                "fontSize": 10,
            },
        }
    ]
    if rs.requisitos.vazao_minima_t_min > 0.0:
        mark_lines.append(
            {
                "yAxis": q_min,
                "lineStyle": {"color": "#059669", "type": "dashed", "width": 1.6},
                "label": {
                    "formatter": f"Q mín = {_fmt_pt(rs.requisitos.vazao_minima_t_min, 2)} t/min",
                    "position": "insideEndTop",
                    "color": "#10B981" if dark else "#047857",
                    "fontSize": 10,
                },
            }
        )

    mark_points = [
        {
            "name": f"z_X={_fmt_pt(rs.nivel_apos_enchimento_m, 2)} m",
            "coord": [t_ench, q_x],
            "itemStyle": {"color": "#7C3AED"},
            "label": {"position": "top", "color": fg, "fontSize": 10},
        }
    ]
    if rs.nivel_ref_vazao_min_m >= rs.nivel_final_m - 1e-9:
        t_fim = round(rs.simulacao_sugerida.resumo.tempo_total_min, 4)
        q_fim = round(rs.simulacao_sugerida.resumo.vazao_final_t_min, 4)
        mark_points.append(
            {
                "name": f"Q_fim={_fmt_pt(rs.simulacao_sugerida.resumo.vazao_final_t_min, 2)}",
                "coord": [t_fim, q_fim],
                "itemStyle": {"color": "#059669"},
                "label": {"position": "top", "align": "right", "color": fg, "fontSize": 10},
            }
        )

    return {
        "backgroundColor": bg,
        "animationDuration": 250,
        "title": {
            "text": "Vazão livre (100% aberta) vs Tempo — Fase de enchimento",
            "subtext": subtitulo,
            "left": "center",
            "textStyle": {"color": fg, "fontSize": 13.5, "fontWeight": 600},
            "subtextStyle": {"color": sub, "fontSize": 10.5},
        },
        "tooltip": {
            "trigger": "axis",
            ":valueFormatter": "(v) => v == null ? '-' : Number(v).toFixed(3) + ' t/min'",
        },
        "toolbox": {
            "right": 14,
            "feature": {
                "dataZoom": {"yAxisIndex": "none", "title": {"zoom": "Zoom", "back": "Resetar"}},
                "saveAsImage": {
                    "type": "png",
                    "pixelRatio": 2,
                    "backgroundColor": bg,
                    "name": "solver_drenagem_throttling",
                    "title": "Salvar PNG",
                },
            },
        },
        "grid": {"left": 62, "right": 28, "top": 66, "bottom": 48},
        "xAxis": {
            "type": "value",
            "name": "Tempo (min)",
            "nameLocation": "middle",
            "nameGap": 28,
            "min": 0,
            "nameTextStyle": {"color": sub},
            "axisLabel": {"color": sub},
            "splitLine": {"lineStyle": {"color": grid_line}},
        },
        "yAxis": {
            "type": "value",
            "name": "Vazão (t/min)",
            "min": 0,
            "nameTextStyle": {"color": sub},
            "axisLabel": {"color": sub},
            "splitLine": {"lineStyle": {"color": grid_line}},
        },
        "series": [
            {
                "name": f"Vazão (Ø{_fmt_pt(rs.diametro_sugerido_mm, 2)} mm)",
                "type": "line",
                "showSymbol": False,
                "smooth": True,
                "lineStyle": {"width": 2.6, "color": cor},
                "itemStyle": {"color": cor},
                "data": dados,
                "markArea": {
                    "silent": True,
                    "itemStyle": {"color": "rgba(124, 58, 237, 0.11)" if not dark else "rgba(167, 139, 250, 0.14)"},
                    "label": {
                        "color": "#6D28D9" if not dark else "#C4B5FD",
                        "fontSize": 10,
                        "position": "insideTop",
                    },
                    "data": [
                        [
                            {"name": "Enchimento", "xAxis": 0},
                            {"xAxis": t_ench},
                        ]
                    ],
                },
                "markLine": {"silent": True, "symbol": ["none", "none"], "data": mark_lines},
                "markPoint": {"symbol": "circle", "symbolSize": 8, "data": mark_points},
            }
        ],
    }


def opcoes_echart_solver_sensibilidade(
    rs: ResultadoSolverDiametro,
    dark: bool = False,
) -> dict[str, Any]:
    """Grafico de sensibilidade: Tempo de enchimento e Vazao no offset/fim vs Ø furo."""
    curva = curva_sensibilidade_diametro(rs, n_pontos=85)
    fg = "#E2E8F0" if dark else "#1E293B"
    sub = "#94A3B8" if dark else "#64748B"
    bg = "#0F172A" if dark else "#FFFFFF"
    grid_line = "#334155" if dark else "#E2E8F0"
    cor_t = "#60A5FA" if dark else "#1E40AF"
    cor_q = "#2DD4BF" if dark else "#0F766E"

    dados_t = [[round(p["diametro_mm"], 3), round(p["tempo_enchimento_min"], 4)] for p in curva]
    dados_q = [[round(p["diametro_mm"], 3), round(p["vazao_ref_t_min"], 4)] for p in curva]

    mark_lines_d: list[dict[str, Any]] = [
        {
            "xAxis": round(rs.diametro_otimo_mm, 3),
            "lineStyle": {"color": "#DC2626", "type": "solid", "width": 1.8},
            "label": {
                "formatter": f"d*={_fmt_pt(rs.diametro_otimo_mm, 2)} mm",
                "position": "insideEndTop",
                "color": "#F87171" if dark else "#B91C1C",
                "fontSize": 10,
            },
        },
        {
            "yAxis": round(rs.requisitos.tempo_enchimento_min, 4),
            "lineStyle": {"color": cor_t, "type": "dashed", "width": 1.1},
            "label": {
                "formatter": f"t máx={_fmt_pt(rs.requisitos.tempo_enchimento_min, 2)} min",
                "position": "insideStartTop",
                "color": cor_t,
                "fontSize": 9.5,
            },
        },
    ]
    if rs.arredondado_comercial:
        mark_lines_d.append(
            {
                "xAxis": round(rs.diametro_sugerido_mm, 3),
                "lineStyle": {"color": "#D97706", "type": "dashed", "width": 1.6},
                "label": {
                    "formatter": f"Sug.={_fmt_pt(rs.diametro_sugerido_mm, 1)} mm",
                    "position": "insideEndBottom",
                    "color": "#FBBF24" if dark else "#B45309",
                    "fontSize": 10,
                },
            }
        )

    mark_lines_q: list[dict[str, Any]] = []
    if rs.requisitos.vazao_minima_t_min > 0.0:
        mark_lines_q.append(
            {
                "yAxis": round(rs.requisitos.vazao_minima_t_min, 4),
                "lineStyle": {"color": cor_q, "type": "dashed", "width": 1.1},
                "label": {
                    "formatter": f"Q mín={_fmt_pt(rs.requisitos.vazao_minima_t_min, 2)} t/min",
                    "position": "insideStartBottom",
                    "color": cor_q,
                    "fontSize": 9.5,
                },
            }
        )

    return {
        "backgroundColor": bg,
        "animationDuration": 250,
        "title": {
            "text": "Sensibilidade ao diâmetro (região viável: Ø ≥ d*)",
            "subtext": f"Restrição dominante: {_label_dominante(rs.restricao_dominante)}",
            "left": "center",
            "textStyle": {"color": fg, "fontSize": 13.5, "fontWeight": 600},
            "subtextStyle": {"color": sub, "fontSize": 10.5},
        },
        "tooltip": {"trigger": "axis"},
        "legend": {
            "top": 42,
            "textStyle": {"color": sub},
            "data": ["Tempo enchimento (min)", "Vazão no offset/fim (t/min)"],
        },
        "toolbox": {
            "right": 14,
            "feature": {
                "saveAsImage": {
                    "type": "png",
                    "pixelRatio": 2,
                    "backgroundColor": bg,
                    "name": "solver_sensibilidade_diametro",
                    "title": "Salvar PNG",
                },
            },
        },
        "grid": {"left": 60, "right": 60, "top": 78, "bottom": 48},
        "xAxis": {
            "type": "value",
            "name": "Ø furo efetivo (mm)",
            "nameLocation": "middle",
            "nameGap": 28,
            "scale": True,
            "nameTextStyle": {"color": sub},
            "axisLabel": {"color": sub},
            "splitLine": {"lineStyle": {"color": grid_line}},
        },
        "yAxis": [
            {
                "type": "value",
                "name": "t_ench (min)",
                "min": 0,
                "nameTextStyle": {"color": cor_t},
                "axisLabel": {"color": sub},
                "splitLine": {"lineStyle": {"color": grid_line}},
            },
            {
                "type": "value",
                "name": "Q_ref (t/min)",
                "min": 0,
                "nameTextStyle": {"color": cor_q},
                "axisLabel": {"color": sub},
                "splitLine": {"show": False},
            },
        ],
        "series": [
            {
                "name": "Tempo enchimento (min)",
                "type": "line",
                "yAxisIndex": 0,
                "showSymbol": False,
                "smooth": True,
                "lineStyle": {"width": 2.4, "color": cor_t},
                "itemStyle": {"color": cor_t},
                "data": dados_t,
                "markLine": {"silent": True, "symbol": ["none", "none"], "data": mark_lines_d},
            },
            {
                "name": "Vazão no offset/fim (t/min)",
                "type": "line",
                "yAxisIndex": 1,
                "showSymbol": False,
                "smooth": True,
                "lineStyle": {"width": 2.4, "type": "dashed", "color": cor_q},
                "itemStyle": {"color": cor_q},
                "data": dados_q,
                "markLine": {"silent": True, "symbol": ["none", "none"], "data": mark_lines_q},
            },
        ],
    }


def gerar_solver_matplotlib(
    rs: ResultadoSolverDiametro,
    nome_cenario: str = "Cenário atual",
    formato: str = "png",
    dpi: int = 300,
) -> bytes:
    """Exporta relatorio visual do solver (Vazao livre + throttling, Sensibilidade e Resumo)."""
    if not TEM_MATPLOTLIB:
        raise RuntimeError(
            "Biblioteca 'matplotlib' nao instalada. Instale com: pip install matplotlib"
        )
    fmt = formato.lower()
    if fmt not in ("png", "svg", "pdf"):
        raise ValueError("Formato invalido; use 'png', 'svg' ou 'pdf'.")

    fig = Figure(figsize=(14.4, 5.4), facecolor="white")
    FigureCanvasAgg(fig)
    gs = fig.add_gridspec(1, 3, width_ratios=[1.15, 1.15, 0.94])
    ax_dren = fig.add_subplot(gs[0, 0])
    ax_sens = fig.add_subplot(gs[0, 1])
    ax_kpi = fig.add_subplot(gs[0, 2])

    # 1) Drenagem livre com fase de enchimento e linha Q_min
    pts = rs.simulacao_sugerida.reamostrar(700)
    t_min = [p.tempo_s / 60.0 for p in pts]
    q_vals = [p.vazao_t_min for p in pts]
    ax_dren.plot(t_min, q_vals, color="#EA580C", linewidth=2.2, label=f"Ø={_fmt_pt(rs.diametro_sugerido_mm, 2)} mm")
    ax_dren.axvspan(0.0, rs.tempo_enchimento_sugerido_min, color="#7C3AED", alpha=0.11, label="Enchimento distribuidor")
    ax_dren.axvline(rs.tempo_enchimento_sugerido_min, color="#7C3AED", linestyle="--", linewidth=1.3)
    if rs.requisitos.vazao_minima_t_min > 0.0:
        ax_dren.axhline(
            rs.requisitos.vazao_minima_t_min,
            color="#059669",
            linestyle="--",
            linewidth=1.3,
            label=f"Q mín = {_fmt_pt(rs.requisitos.vazao_minima_t_min, 2)} t/min",
        )
    ax_dren.scatter([rs.tempo_enchimento_sugerido_min], [rs.vazao_apos_enchimento_sugerido_t_min], color="#7C3AED", s=34, zorder=5)
    ax_dren.set_title("Vazão livre vs Tempo\n(após linha tracejada: início throttling)", fontsize=10, fontweight="bold")
    ax_dren.set_xlabel("Tempo (min)", fontsize=9)
    ax_dren.set_ylabel("Vazão (t/min)", fontsize=9)
    ax_dren.set_xlim(left=0.0)
    ax_dren.set_ylim(bottom=0.0)
    ax_dren.grid(True, linestyle=":", alpha=0.5)
    ax_dren.legend(fontsize=7.5, loc="upper right")

    # 2) Sensibilidade ao diametro (eixo duplo)
    curva = curva_sensibilidade_diametro(rs, n_pontos=85)
    ds = [p["diametro_mm"] for p in curva]
    ts = [p["tempo_enchimento_min"] for p in curva]
    qs = [p["vazao_ref_t_min"] for p in curva]
    l1, = ax_sens.plot(ds, ts, color="#1E40AF", linewidth=2.1, label="t_ench (min)")
    ax_sens.axhline(rs.requisitos.tempo_enchimento_min, color="#1E40AF", linestyle=":", linewidth=1.1)
    l_opt = ax_sens.axvline(rs.diametro_otimo_mm, color="#DC2626", linewidth=1.6, label=f"d*={_fmt_pt(rs.diametro_otimo_mm, 2)} mm")
    extra_handles = [l_opt]
    if rs.arredondado_comercial:
        l_sug = ax_sens.axvline(rs.diametro_sugerido_mm, color="#D97706", linestyle="--", linewidth=1.4, label=f"Sug.={_fmt_pt(rs.diametro_sugerido_mm, 1)} mm")
        extra_handles.append(l_sug)
    ax_sens.axvspan(rs.diametro_otimo_mm, ds[-1], color="#15803D", alpha=0.06)
    ax_sens.set_xlabel("Ø furo efetivo (mm)", fontsize=9)
    ax_sens.set_ylabel("Tempo enchimento (min)", fontsize=9, color="#1E40AF")
    ax_sens.set_ylim(bottom=0.0)
    ax_sens.grid(True, linestyle=":", alpha=0.5)

    ax_sens2 = ax_sens.twinx()
    l2, = ax_sens2.plot(ds, qs, color="#0F766E", linewidth=2.1, linestyle="--", label="Q_ref (t/min)")
    if rs.requisitos.vazao_minima_t_min > 0.0:
        ax_sens2.axhline(rs.requisitos.vazao_minima_t_min, color="#0F766E", linestyle=":", linewidth=1.1)
    ax_sens2.set_ylabel("Vazão no offset/fim (t/min)", fontsize=9, color="#0F766E")
    ax_sens2.set_ylim(bottom=0.0)
    ax_sens.set_title("Sensibilidade ao Ø\n(região viável à direita de d*)", fontsize=10, fontweight="bold")
    handles = [l1, l2] + extra_handles
    ax_sens.legend(handles=handles, fontsize=7.2, loc="upper center", ncol=2, framealpha=0.9)

    # 3) Resumo do solver
    ax_kpi.set_axis_off()
    ax_kpi.set_title("Resumo do dimensionamento", fontsize=10, fontweight="bold")
    ax_kpi.add_patch(
        Rectangle((0.02, 0.03), 0.96, 0.92, transform=ax_kpi.transAxes, facecolor="#F8FAFC", edgecolor="#CBD5E1", linewidth=1.1)
    )
    lbl_ref = f"z=0 (h={_fmt_pt(rs.altura_ferrostatica_ref_m, 2)} m)" if rs.nivel_ref_vazao_min_m == 0.0 else f"zf={_fmt_pt(rs.nivel_ref_vazao_min_m, 2)} m"
    linhas = [
        ("Dominante:", _label_dominante(rs.restricao_dominante)),
        ("d_min enchimento:", f"{_fmt_pt(rs.diametro_min_enchimento_mm, 2)} mm"),
        ("d_min vazão mín.:", f"{_fmt_pt(rs.diametro_min_vazao_mm, 2)} mm"),
        ("d* ótimo (teórico):", f"{_fmt_pt(rs.diametro_otimo_mm, 2)} mm"),
        ("Ø sugerido (↑):", f"{_fmt_pt(rs.diametro_sugerido_mm, 2)} mm"),
        ("Massa dist. (X):", f"{_fmt_pt(rs.requisitos.massa_distribuidor_t, 1)} t"),
        ("t_ench (limite):", f"{_fmt_pt(rs.tempo_enchimento_sugerido_min, 2)} / {_fmt_pt(rs.requisitos.tempo_enchimento_min, 2)} min"),
        ("Folga enchimento:", f"+{_fmt_pt(rs.folga_tempo_enchimento_s, 1)} s"),
        ("Ref. Q mínima:", lbl_ref),
        ("Q_ref (mínimo):", f"{_fmt_pt(rs.vazao_ref_sugerido_t_min, 3)} / {_fmt_pt(rs.requisitos.vazao_minima_t_min, 3)} t/min"),
        ("Throttling (z_X):", f"{_fmt_pt(rs.nivel_apos_enchimento_m, 2)} m ({_fmt_pt(rs.vazao_apos_enchimento_sugerido_t_min, 2)} t/min)"),
        ("Razão d/D_inf:", f"{_fmt_pt(rs.razao_furo_fundo_sugerido, 3)}"),
    ]
    y_pos = 0.87
    for k, v in linhas:
        ax_kpi.text(0.06, y_pos, k, transform=ax_kpi.transAxes, fontsize=7.9, fontweight="bold", color="#334155", va="center")
        ax_kpi.text(0.94, y_pos, v, transform=ax_kpi.transAxes, fontsize=7.9, color="#0F172A", ha="right", va="center")
        y_pos -= 0.072

    geo = rs.geometria
    op = rs.operacao_base
    fig.suptitle(f"Solver de Diâmetro Mínimo — {nome_cenario}", fontsize=12.8, fontweight="bold", y=0.98)
    rodape = (
        f"D_inf={geo.diametro_inferior_m:.2f} m | D_sup={geo.diametro_superior_m:.2f} m | "
        f"H={geo.altura_interna_m:.2f} m | offset={geo.offset_saida_m:.2f} m | "
        f"Cd={op.cd:.2f} | ρ={op.densidade_t_m3:.2f} t/m³ | z₀={rs.nivel_inicial_m:.2f} m | zf={rs.nivel_final_m:.2f} m"
    )
    fig.text(0.5, 0.015, rodape, ha="center", va="bottom", fontsize=8.2, color="#334155")
    fig.tight_layout(rect=[0.0, 0.04, 1.0, 0.92])

    buf = io.BytesIO()
    fig.savefig(buf, format=fmt, dpi=dpi if fmt == "png" else None, facecolor="white")
    return buf.getvalue()


def _montar_linhas_tabela(resultado: ResultadoSimulacao, max_linhas: int = 1000) -> list[dict[str, Any]]:
    pontos = resultado.reamostrar(max_linhas) if len(resultado.serie) > max_linhas else resultado.serie
    return [
        {
            "tempo_min": round(p.tempo_s / 60.0, 3),
            "tempo_s": round(p.tempo_s, 2),
            "nivel_m": round(p.nivel_m, 4),
            "altura_ferrostatica_m": round(p.altura_ferrostatica_m, 4),
            "volume_restante_m3": round(p.volume_restante_m3, 3),
            "massa_restante_t": round(p.massa_restante_t, 3),
            "vazao_t_min": round(p.vazao_t_min, 3),
            "velocidade_jato_m_s": round(p.velocidade_jato_m_s, 3),
        }
        for p in pontos
    ]


@ui.page("/")
def pagina_principal() -> None:
    """Constroi a pagina principal isolada por aba/cliente."""
    ui.colors(
        primary="#1E40AF",
        secondary="#0F766E",
        accent="#D97706",
        positive="#15803D",
        warning="#B45309",
        negative="#B91C1C",
    )
    dark = ui.dark_mode(value=False)

    estado: dict[str, Any] = {
        "resultado": None,
        "cenarios": [],
        "auto": True,
        "inverter_x": False,
        "resultado_solver": None,
    }

    # --- Cabecalho ---
    with ui.header(elevated=True).classes("items-center justify-between px-4 py-2"):
        with ui.row().classes("items-center gap-3"):
            btn_drawer = ui.button(icon="menu").props("flat round dense color=white")
            ui.icon("local_fire_department", size="sm").classes("text-amber-300")
            with ui.column().classes("gap-0"):
                ui.label("Simulador de Drenagem de Panela").classes("text-base font-semibold leading-tight")
                ui.label("Tronco de cone · Torricelli · v0.3.0").classes("text-xs opacity-80 leading-tight")
        with ui.row().classes("items-center gap-3"):
            ui.badge("CLI + NiceGUI", color="secondary").props("outline")
            switch_dark = ui.switch("Modo escuro").props("color=amber keep-color")
            switch_dark.bind_value(dark)

    # --- Barra lateral de parametros ---
    drawer = ui.left_drawer(value=True, bordered=True).props("width=340").classes("p-3")
    btn_drawer.on_click(drawer.toggle)

    with drawer:
        with ui.column().classes("w-full gap-3"):
            ui.label("Parâmetros do cenário").classes("text-sm font-bold uppercase tracking-wide opacity-80")
            inp_nome = ui.input("Nome do cenário", value="Base (Ø50 mm)").classes("w-full").props("dense outlined")

            with ui.expansion("Geometria (face quente)", icon="architecture", value=True).classes("w-full"):
                with ui.column().classes("w-full gap-2 pt-1"):
                    in_d_inf = ui.number("D inferior no fundo (m)", value=2.5, min=0.1, step=0.05).classes("w-full").props("dense outlined")
                    in_d_sup = ui.number("D superior na boca (m)", value=3.0, min=0.1, step=0.05).classes("w-full").props("dense outlined")
                    in_alt = ui.number("Altura interna H (m)", value=3.5, min=0.1, step=0.05).classes("w-full").props("dense outlined")
                    in_off = ui.number("Offset saída e (m)", value=0.4, min=0.0, step=0.05).classes("w-full").props("dense outlined")

            with ui.expansion("Operação e hidráulica", icon="tune", value=True).classes("w-full"):
                with ui.column().classes("w-full gap-2 pt-1"):
                    in_modo_ini = ui.radio(
                        {"nivel": "Por nível (m)", "massa": "Por massa (t)"},
                        value="nivel",
                    ).props("inline dense")
                    in_z0 = ui.number("Nível inicial z₀ (m)", value=3.5, min=0.01, step=0.05).classes("w-full").props("dense outlined")
                    in_m0 = ui.number("Massa inicial (t)", value=120.0, min=0.1, step=1.0).classes("w-full").props("dense outlined")
                    in_m0.set_visibility(False)
                    in_zf = ui.number("Nível final zf (m)", value=0.0, min=0.0, step=0.05).classes("w-full").props("dense outlined")
                    in_furo = ui.number("Ø efetivo do furo (mm)", value=50.0, min=1.0, step=1.0).classes("w-full").props("dense outlined")
                    in_cd = ui.number("Coeficiente Cd", value=0.93, min=0.01, max=1.0, step=0.01).classes("w-full").props("dense outlined")
                    in_rho = ui.number("Densidade (t/m³)", value=7.0, min=0.5, step=0.1).classes("w-full").props("dense outlined")

            with ui.expansion("Método e amostragem", icon="settings", value=False).classes("w-full"):
                with ui.column().classes("w-full gap-2 pt-1"):
                    in_metodo = ui.select(
                        {"analitico": "Analítico (exato)", "numerico": "Numérico (Heun + evento)"},
                        value="analitico",
                        label="Método de cálculo",
                    ).classes("w-full").props("dense outlined")
                    in_dt = ui.number("Passo integração (s)", value=1.0, min=0.01, step=0.5).classes("w-full").props("dense outlined")
                    in_dt.set_visibility(False)
                    in_reg = ui.number("Passo registro CSV (s)", value=1.0, min=0.1, step=0.5).classes("w-full").props("dense outlined")

            switch_auto = ui.switch("Atualizar automaticamente", value=True).props("dense")
            with ui.row().classes("w-full gap-2"):
                btn_simular = ui.button("Simular", icon="play_arrow", color="primary").classes("flex-1")
                btn_fixar = ui.button("Comparar", icon="add_chart", color="secondary").props("outline")

            ui.separator()
            ui.label(
                "Dica: o comando CLI em simulador_panela_v2.py continua independente "
                "para uso em lotes e automações."
            ).classes("text-xs opacity-70")

    # --- Area principal ---
    with ui.column().classes("w-full max-w-screen-2xl mx-auto p-4 gap-4"):
        # Container de erros e alertas
        box_feedback = ui.column().classes("w-full gap-2")

        # KPIs
        with ui.grid(columns=5).classes("w-full gap-3"):
            def criar_kpi(titulo: str, icone: str, cor: str):
                with ui.card().classes("w-full p-3 shadow-sm"):
                    with ui.row().classes("items-center justify-between w-full"):
                        ui.label(titulo).classes("text-xs font-medium uppercase opacity-70")
                        ui.icon(icone, size="xs").classes(cor)
                    lbl_val = ui.label("—").classes("text-xl font-bold mt-1")
                    lbl_sub = ui.label(" ").classes("text-xs opacity-70")
                return lbl_val, lbl_sub

            kpi_tempo_v, kpi_tempo_s = criar_kpi("Tempo total", "timer", "text-primary")
            kpi_vazao_v, kpi_vazao_s = criar_kpi("Vazão (ini → fim)", "speed", "text-amber-600")
            kpi_massa_v, kpi_massa_s = criar_kpi("Massa drenada", "scale", "text-teal-700")
            kpi_borda_v, kpi_borda_s = criar_kpi("Borda livre", "vertical_align_top", "text-emerald-700")
            kpi_jato_v, kpi_jato_s = criar_kpi("Vel. do jato", "waves", "text-sky-700")

        # Abas principais
        with ui.tabs().classes("w-full") as tabs:
            tab_curvas = ui.tab("Curvas e Desenho 2D", icon="show_chart")
            tab_solver = ui.tab("Solver de Diâmetro", icon="calculate")
            tab_comp = ui.tab("Comparar Cenários", icon="compare")
            tab_tab = ui.tab("Tabela de Dados", icon="table_chart")

        with ui.tab_panels(tabs, value=tab_curvas).classes("w-full bg-transparent p-0"):
            # ABA 1: Curvas + Corte 2D + Exportacao
            with ui.tab_panel(tab_curvas).classes("p-0 pt-2"):
                with ui.row().classes("w-full items-center flex-wrap gap-2 mb-3"):
                    ui.label("Exportar:").classes("text-xs font-semibold uppercase opacity-70")
                    btn_exp_png = ui.button("Painel PNG (300 DPI)", icon="image", color="primary").props("dense outline")
                    btn_exp_svg = ui.button("Painel SVG", icon="polyline", color="primary").props("dense outline")
                    btn_exp_pdf = ui.button("Painel PDF", icon="picture_as_pdf", color="primary").props("dense outline")
                    btn_exp_corte = ui.button("Corte 2D (SVG)", icon="architecture", color="secondary").props("dense outline")
                    btn_exp_csv_pt = ui.button("CSV Excel PT-BR", icon="download", color="secondary").props("dense outline")
                    btn_exp_csv_std = ui.button("CSV Padrão", icon="download", color="grey-7").props("dense outline")
                    if not TEM_MATPLOTLIB:
                        ui.badge("matplotlib ausente (PNG/PDF 300 DPI desativados)", color="warning")

                with ui.row().classes("w-full gap-4 items-stretch no-wrap flex-wrap lg:flex-nowrap"):
                    with ui.column().classes("w-full lg:w-7/12 gap-4"):
                        with ui.card().classes("w-full p-2 shadow-sm"):
                            chart_vazao = ui.echart({}, renderer="canvas").classes("w-full h-64")
                        with ui.card().classes("w-full p-2 shadow-sm"):
                            with ui.row().classes("w-full items-center justify-end px-2 pt-1"):
                                switch_inv_x_curva = ui.switch(
                                    "Inverter eixo X (cheia → vazia)",
                                    value=False,
                                ).props("dense size=sm color=deep-purple")
                            chart_vazao_nivel = ui.echart({}, renderer="canvas").classes("w-full h-72")

                    with ui.column().classes("w-full lg:w-5/12 gap-4"):
                        with ui.card().classes("w-full p-3 shadow-sm"):
                            svg_corte = ui.html("", sanitize=False).classes("w-full")
                            ui.label(
                                "Use o ícone de câmera no canto superior direito de cada gráfico "
                                "interativo para baixar PNG rápido (2x) direto pelo navegador, ou "
                                "os botões acima para relatório em 300 DPI / vetorial."
                            ).classes("text-xs opacity-70 mt-2")

                        with ui.card().classes("w-full p-3 shadow-sm"):
                            ui.label("Resumo técnico e limites").classes("text-sm font-semibold mb-1")
                            lbl_meta = ui.label("—").classes("text-xs leading-relaxed opacity-85")

                with ui.card().classes("w-full p-2 shadow-sm mt-4"):
                    chart_nivel = ui.echart({}, renderer="canvas").classes("w-full h-72")

            # ABA 1.5: Solver de diametro minimo
            with ui.tab_panel(tab_solver).classes("p-0 pt-2"):
                with ui.card().classes("w-full p-4 shadow-sm mb-4"):
                    with ui.row().classes("w-full items-center justify-between flex-wrap gap-2 mb-2"):
                        with ui.column().classes("gap-0"):
                            ui.label("Dimensionamento do menor diâmetro efetivo").classes("text-base font-semibold")
                            ui.label(
                                "Encontra o menor Ø possível que enche o distribuidor no tempo limite e atende "
                                "à vazão mínima desejada. Geometria, offset, Cd, ρ e níveis vêm da barra lateral."
                            ).classes("text-xs opacity-75")
                        ui.badge("Menor Ø = melhor performance", color="secondary").props("outline")

                    with ui.grid(columns=5).classes("w-full gap-3 mt-2"):
                        in_sol_massa = ui.number(
                            "Massa do distribuidor X (t)", value=40.0, min=0.5, step=1.0
                        ).classes("w-full").props("dense outlined")
                        in_sol_tempo = ui.number(
                            "Tempo máx. enchimento (min)", value=5.0, min=0.1, step=0.25
                        ).classes("w-full").props("dense outlined")
                        in_sol_qmin = ui.number(
                            "Vazão mínima no offset/fim (t/min)", value=3.0, min=0.0, step=0.25
                        ).classes("w-full").props("dense outlined")
                        in_sol_passo = ui.select(
                            {
                                "0": "Exato (contínuo)",
                                "1": "Múltiplo de 1 mm",
                                "2": "Múltiplo de 2 mm",
                                "5": "Múltiplo de 5 mm",
                                "10": "Múltiplo de 10 mm",
                            },
                            value="5",
                            label="Arredondamento comercial ↑",
                        ).classes("w-full").props("dense outlined")
                        with ui.column().classes("gap-1 justify-center"):
                            ui.label("Ponto da vazão mínima:").classes("text-xs font-medium opacity-75")
                            in_sol_ref = ui.radio(
                                {
                                    "offset_z0": "No offset (z = 0)",
                                    "nivel_final": "No nível final (zf)",
                                },
                                value="offset_z0",
                            ).props("inline dense")

                    with ui.row().classes("w-full items-center flex-wrap gap-2 mt-3"):
                        btn_sol_calc = ui.button("Calcular diâmetro ótimo", icon="calculate", color="primary").props("dense")
                        btn_sol_aplicar = ui.button("Aplicar Ø sugerido ao simulador", icon="check_circle", color="secondary").props("dense")
                        btn_sol_comp = ui.button("Fixar na Comparação", icon="add_chart", color="secondary").props("dense outline")
                        ui.space()
                        btn_sol_png = ui.button("Solver PNG (300 DPI)", icon="image", color="primary").props("dense outline")
                        btn_sol_svg = ui.button("SVG", icon="polyline", color="primary").props("dense outline")
                        btn_sol_pdf = ui.button("PDF", icon="picture_as_pdf", color="primary").props("dense outline")

                box_sol_feedback = ui.column().classes("w-full gap-2 mb-3")

                with ui.grid(columns=5).classes("w-full gap-3 mb-4"):
                    sol_kpi_opt_v, sol_kpi_opt_s = criar_kpi("Menor Ø teórico (d*)", "straighten", "text-red-700")
                    sol_kpi_sug_v, sol_kpi_sug_s = criar_kpi("Ø sugerido (com. ↑)", "verified", "text-amber-600")
                    sol_kpi_tench_v, sol_kpi_tench_s = criar_kpi("Tempo enchimento", "timer", "text-primary")
                    sol_kpi_qref_v, sol_kpi_qref_s = criar_kpi("Vazão no offset / fim", "speed", "text-teal-700")
                    sol_kpi_thr_v, sol_kpi_thr_s = criar_kpi("Início throttling (z_X)", "tune", "text-purple-700")

                with ui.row().classes("w-full gap-4 items-stretch no-wrap flex-wrap lg:flex-nowrap mb-4"):
                    with ui.card().classes("w-full lg:w-6/12 p-2 shadow-sm"):
                        chart_sol_dren = ui.echart({}, renderer="canvas").classes("w-full h-80")
                    with ui.card().classes("w-full lg:w-6/12 p-2 shadow-sm"):
                        chart_sol_sens = ui.echart({}, renderer="canvas").classes("w-full h-80")

                tabela_solver = ui.table(
                    columns=[
                        {"name": "rotulo", "label": "Critério / Candidato", "field": "rotulo", "align": "left"},
                        {"name": "diametro", "label": "Ø (mm)", "field": "diametro", "align": "right"},
                        {"name": "t_ench", "label": "t_ench (min)", "field": "t_ench", "align": "right"},
                        {"name": "ok_ench", "label": "Atende t_ench?", "field": "ok_ench", "align": "center"},
                        {"name": "q_ref", "label": "Q offset/fim (t/min)", "field": "q_ref", "align": "right"},
                        {"name": "ok_q", "label": "Atende Q_min?", "field": "ok_q", "align": "center"},
                        {"name": "q_x", "label": "Q(z_X) throttling", "field": "q_x", "align": "right"},
                        {"name": "t_tot", "label": "Tempo livre total (min)", "field": "t_tot", "align": "right"},
                        {"name": "ratio", "label": "d/D_inf", "field": "ratio", "align": "right"},
                    ],
                    rows=[],
                    row_key="rotulo",
                ).classes("w-full mb-2").props("flat bordered dense")

                lbl_sol_nota = ui.label(
                    "Nota: após atingir X toneladas no distribuidor (z_X), o Slide Gate entra em modo "
                    "abre-e-fecha (throttling). A curva exibida mantém a válvula 100% aberta para mostrar "
                    "a capacidade máxima disponível; o tempo real de corrida será superior ao tempo livre."
                ).classes("text-xs opacity-75")

            # ABA 2: Comparacao de cenarios
            with ui.tab_panel(tab_comp).classes("p-0 pt-2"):
                with ui.row().classes("w-full items-center justify-between flex-wrap gap-2 mb-3"):
                    with ui.row().classes("items-center gap-3 flex-wrap"):
                        in_metrica_comp = ui.radio(
                            {
                                "vazao": "Vazão vs Tempo",
                                "vazao_nivel": "Vazão vs Nível",
                                "massa": "Massa vs Tempo",
                                "nivel": "Nível vs Tempo",
                            },
                            value="vazao",
                        ).props("inline dense")
                        switch_inv_x_comp = ui.switch(
                            "Inverter eixo X (cheia → vazia)",
                            value=False,
                        ).props("dense size=sm color=deep-purple")
                        switch_inv_x_comp.set_visibility(False)
                    with ui.row().classes("items-center gap-2"):
                        btn_comp_add = ui.button("Fixar cenário atual", icon="add_chart", color="secondary").props("dense")
                        btn_comp_png = ui.button("Exportar Comparação PNG", icon="image", color="primary").props("dense outline")
                        btn_comp_clear = ui.button("Limpar lista", icon="delete_sweep", color="negative").props("dense flat")

                box_comp_vazio = ui.card().classes("w-full p-6 items-center text-center shadow-sm")
                with box_comp_vazio:
                    ui.icon("compare_arrows", size="lg").classes("opacity-40")
                    ui.label("Nenhum cenário salvo para comparação.").classes("font-medium")
                    ui.label(
                        "Ajuste os parâmetros (por exemplo, Ø furo de 50, 60 e 70 mm) "
                        "e clique em 'Comparar' na barra lateral ou 'Fixar cenário atual'."
                    ).classes("text-xs opacity-70")

                box_comp_conteudo = ui.column().classes("w-full gap-4")
                box_comp_conteudo.set_visibility(False)
                with box_comp_conteudo:
                    with ui.card().classes("w-full p-2 shadow-sm"):
                        chart_comp = ui.echart({}, renderer="canvas").classes("w-full h-96")
                    tabela_comp = ui.table(
                        columns=[
                            {"name": "nome", "label": "Cenário", "field": "nome", "align": "left"},
                            {"name": "furo", "label": "Ø furo (mm)", "field": "furo", "align": "right"},
                            {"name": "cd", "label": "Cd", "field": "cd", "align": "right"},
                            {"name": "massa", "label": "Massa dren. (t)", "field": "massa", "align": "right"},
                            {"name": "q0", "label": "Q ini (t/min)", "field": "q0", "align": "right"},
                            {"name": "qf", "label": "Q fim (t/min)", "field": "qf", "align": "right"},
                            {"name": "qmed", "label": "Q med (t/min)", "field": "qmed", "align": "right"},
                            {"name": "tempo", "label": "Tempo (min)", "field": "tempo", "align": "right"},
                        ],
                        rows=[],
                        row_key="nome",
                    ).classes("w-full").props("flat bordered dense")

            # ABA 3: Tabela de dados
            with ui.tab_panel(tab_tab).classes("p-0 pt-2"):
                with ui.row().classes("w-full items-center justify-between mb-2"):
                    lbl_info_tab = ui.label("—").classes("text-xs opacity-75")
                    with ui.row().classes("gap-2"):
                        btn_tab_csv_pt = ui.button("CSV Excel PT-BR (;)", icon="download", color="secondary").props("dense outline")
                        btn_tab_csv_std = ui.button("CSV Padrão (,)", icon="download", color="grey-7").props("dense outline")

                tabela_dados = ui.table(
                    columns=[
                        {"name": "tempo_min", "label": "Tempo (min)", "field": "tempo_min", "align": "right"},
                        {"name": "tempo_s", "label": "Tempo (s)", "field": "tempo_s", "align": "right"},
                        {"name": "nivel_m", "label": "Nível (m)", "field": "nivel_m", "align": "right"},
                        {"name": "altura_ferrostatica_m", "label": "h ferrostát. (m)", "field": "altura_ferrostatica_m", "align": "right"},
                        {"name": "volume_restante_m3", "label": "Vol. rest. (m³)", "field": "volume_restante_m3", "align": "right"},
                        {"name": "massa_restante_t", "label": "Massa rest. (t)", "field": "massa_restante_t", "align": "right"},
                        {"name": "vazao_t_min", "label": "Vazão (t/min)", "field": "vazao_t_min", "align": "right"},
                        {"name": "velocidade_jato_m_s", "label": "Vel. jato (m/s)", "field": "velocidade_jato_m_s", "align": "right"},
                    ],
                    rows=[],
                    row_key="tempo_s",
                    pagination=15,
                ).classes("w-full").props("flat bordered dense")

    # --- Funcoes de controle e atualizacao ---
    def _num(val: Any) -> float:
        return float("nan") if val is None else float(val)

    def coletar_objetos() -> tuple[GeometriaPanela, ParametrosOperacao, ConfigSimulacao]:
        geo = GeometriaPanela(
            diametro_inferior_m=_num(in_d_inf.value),
            diametro_superior_m=_num(in_d_sup.value),
            altura_interna_m=_num(in_alt.value),
            offset_saida_m=_num(in_off.value),
        )
        usar_massa = in_modo_ini.value == "massa"
        op = ParametrosOperacao(
            densidade_t_m3=_num(in_rho.value),
            diametro_furo_mm=_num(in_furo.value),
            cd=_num(in_cd.value),
            nivel_inicial_m=None if usar_massa else _num(in_z0.value),
            massa_inicial_t=_num(in_m0.value) if usar_massa else None,
            nivel_final_m=_num(in_zf.value),
        )
        metodo: MetodoIntegracao = "numerico" if in_metodo.value == "numerico" else "analitico"
        cfg = ConfigSimulacao(
            metodo=metodo,
            passo_integracao_s=_num(in_dt.value),
            passo_registro_s=_num(in_reg.value),
        )
        return geo, op, cfg

    def renderizar_feedback(erros: list[str], alertas: list[str]) -> None:
        box_feedback.clear()
        with box_feedback:
            if erros:
                with ui.card().classes("w-full p-3 border border-red-400 bg-red-50 dark:bg-red-950"):
                    with ui.row().classes("items-center gap-2"):
                        ui.icon("error", color="negative")
                        ui.label("Parâmetros inválidos — corrija para simular:").classes("font-semibold text-sm text-negative")
                    for msg in erros:
                        ui.label(f"• {msg}").classes("text-xs")
            if alertas:
                with ui.expansion(
                    f"Alertas operacionais ({len(alertas)})",
                    icon="warning",
                    value=False,
                ).classes("w-full border border-amber-400 rounded-md"):
                    with ui.column().classes("gap-1 p-2"):
                        for msg in alertas:
                            ui.label(f"• {msg}").classes("text-xs")

    def atualizar_graficos_e_corte() -> None:
        res: ResultadoSimulacao | None = estado["resultado"]
        if res is None:
            return
        is_dark = bool(dark.value)
        inv_x = bool(estado["inverter_x"])
        chart_vazao.options.clear()
        chart_vazao.options.update(opcoes_echart_vazao(res, dark=is_dark))
        chart_vazao.update()

        chart_vazao_nivel.options.clear()
        chart_vazao_nivel.options.update(opcoes_echart_vazao_nivel(res, dark=is_dark, inverter_x=inv_x))
        chart_vazao_nivel.update()

        chart_nivel.options.clear()
        chart_nivel.options.update(opcoes_echart_nivel_massa(res, dark=is_dark))
        chart_nivel.update()

        svg_corte.set_content(
            gerar_svg_corte_panela(
                res.geometria,
                res.resumo.nivel_inicial_m,
                res.resumo.nivel_final_m,
                res.operacao.diametro_furo_mm,
                dark=is_dark,
            )
        )
        atualizar_aba_comparacao()
        atualizar_graficos_solver()

    def atualizar_aba_comparacao() -> None:
        metrica_atual = str(in_metrica_comp.value)
        switch_inv_x_comp.set_visibility(metrica_atual == "vazao_nivel")
        cenarios: list[CenarioSalvo] = estado["cenarios"]
        tem = bool(cenarios)
        box_comp_vazio.set_visibility(not tem)
        box_comp_conteudo.set_visibility(tem)
        if not tem:
            return

        is_dark = bool(dark.value)
        inv_x = bool(estado["inverter_x"])
        chart_comp.options.clear()
        chart_comp.options.update(
            opcoes_echart_comparacao(
                cenarios,
                metrica=metrica_atual,
                dark=is_dark,
                inverter_x=inv_x,
            )
        )
        chart_comp.update()

        tabela_comp.rows = [
            {
                "nome": c.nome,
                "furo": f"{c.resultado.operacao.diametro_furo_mm:.1f}",
                "cd": f"{c.resultado.operacao.cd:.2f}",
                "massa": f"{c.resultado.resumo.massa_drenada_t:.2f}",
                "q0": f"{c.resultado.resumo.vazao_inicial_t_min:.3f}",
                "qf": f"{c.resultado.resumo.vazao_final_t_min:.3f}",
                "qmed": f"{c.resultado.resumo.vazao_media_t_min:.3f}",
                "tempo": f"{c.resultado.resumo.tempo_total_min:.2f}",
            }
            for c in cenarios
        ]
        tabela_comp.update()

    def coletar_requisitos_solver() -> RequisitosSolverDiametro:
        passo_raw = float(in_sol_passo.value or "0")
        return RequisitosSolverDiametro(
            massa_distribuidor_t=_num(in_sol_massa.value),
            tempo_enchimento_min=_num(in_sol_tempo.value),
            vazao_minima_t_min=_num(in_sol_qmin.value),
            referencia_vazao_min="nivel_final" if in_sol_ref.value == "nivel_final" else "offset_z0",
            passo_comercial_mm=passo_raw if passo_raw > 0.0 else None,
        )

    def renderizar_feedback_solver(erros: list[str], alertas: list[str]) -> None:
        box_sol_feedback.clear()
        with box_sol_feedback:
            if erros:
                with ui.card().classes("w-full p-3 border border-red-400 bg-red-50 dark:bg-red-950"):
                    with ui.row().classes("items-center gap-2"):
                        ui.icon("error", color="negative")
                        ui.label("Não foi possível dimensionar o diâmetro:").classes("font-semibold text-sm text-negative")
                    for msg in erros:
                        ui.label(f"• {msg}").classes("text-xs")
            if alertas:
                with ui.expansion(
                    f"Alertas do solver ({len(alertas)})",
                    icon="warning",
                    value=False,
                ).classes("w-full border border-amber-400 rounded-md"):
                    with ui.column().classes("gap-1 p-2"):
                        for msg in alertas:
                            ui.label(f"• {msg}").classes("text-xs")

    def atualizar_graficos_solver() -> None:
        rs: ResultadoSolverDiametro | None = estado["resultado_solver"]
        if rs is None:
            return
        is_dark = bool(dark.value)
        chart_sol_dren.options.clear()
        chart_sol_dren.options.update(opcoes_echart_solver_drenagem(rs, dark=is_dark))
        chart_sol_dren.update()

        chart_sol_sens.options.clear()
        chart_sol_sens.options.update(opcoes_echart_solver_sensibilidade(rs, dark=is_dark))
        chart_sol_sens.update()

    def executar_solver_ui(notificar_erro: bool = False) -> None:
        geo, op, cfg = coletar_objetos()
        req = coletar_requisitos_solver()
        diag, _, _, _ = validar_solver_diametro(geo, op, req)
        if not diag.valido:
            estado["resultado_solver"] = None
            renderizar_feedback_solver(diag.erros, diag.alertas)
            if notificar_erro:
                ui.notify("Existem parâmetros inválidos no solver.", type="negative")
            return

        try:
            rs = resolver_diametro_minimo(geo, op, req, cfg)
        except (ValueError, RuntimeError) as exc:
            estado["resultado_solver"] = None
            renderizar_feedback_solver([str(exc)], diag.alertas)
            if notificar_erro:
                ui.notify(str(exc), type="negative")
            return

        estado["resultado_solver"] = rs
        renderizar_feedback_solver([], rs.validacao.alertas)

        sol_kpi_opt_v.set_text(f"{_fmt_pt(rs.diametro_otimo_mm, 2)} mm")
        sol_kpi_opt_s.set_text(f"Limitante: {_label_dominante(rs.restricao_dominante)}")
        sol_kpi_sug_v.set_text(f"{_fmt_pt(rs.diametro_sugerido_mm, 2)} mm")
        if rs.arredondado_comercial:
            sol_kpi_sug_s.set_text(
                f"+{_fmt_pt(rs.diametro_sugerido_mm - rs.diametro_otimo_mm, 2)} mm (múltiplo {req.passo_comercial_mm:.0f} mm)"
            )
        else:
            sol_kpi_sug_s.set_text("Sem arredondamento adicional")

        sol_kpi_tench_v.set_text(f"{_fmt_pt(rs.tempo_enchimento_sugerido_min, 2)} min")
        sol_kpi_tench_s.set_text(
            f"Alvo ≤ {_fmt_pt(req.tempo_enchimento_min, 2)} min | folga {_fmt_pt(rs.folga_tempo_enchimento_s, 1)} s"
        )
        ref_txt = "z=0 (offset)" if rs.nivel_ref_vazao_min_m == 0.0 else f"zf={_fmt_pt(rs.nivel_ref_vazao_min_m, 2)} m"
        sol_kpi_qref_v.set_text(f"{_fmt_pt(rs.vazao_ref_sugerido_t_min, 2)} t/min")
        sol_kpi_qref_s.set_text(
            f"em {ref_txt} | alvo ≥ {_fmt_pt(req.vazao_minima_t_min, 2)} (+{_fmt_pt(rs.folga_vazao_min_t_min, 2)})"
        )
        sol_kpi_thr_v.set_text(f"z={_fmt_pt(rs.nivel_apos_enchimento_m, 2)} m")
        sol_kpi_thr_s.set_text(
            f"Q(z_X)={_fmt_pt(rs.vazao_apos_enchimento_sugerido_t_min, 2)} t/min | rest. {_fmt_pt(rs.massa_apos_enchimento_t, 1)} t"
        )

        tabela_solver.rows = [
            {
                "rotulo": linha.rotulo,
                "diametro": _fmt_pt(linha.diametro_mm, 2),
                "t_ench": _fmt_pt(linha.tempo_enchimento_min, 2),
                "ok_ench": "Sim" if linha.atende_enchimento else "Não",
                "q_ref": _fmt_pt(linha.vazao_ref_t_min, 3),
                "ok_q": "Sim" if linha.atende_vazao_min else "Não",
                "q_x": _fmt_pt(linha.vazao_apos_enchimento_t_min, 3),
                "t_tot": _fmt_pt(linha.tempo_total_livre_min, 2),
                "ratio": _fmt_pt(linha.razao_furo_fundo, 3),
            }
            for linha in rs.comparativo
        ]
        tabela_solver.update()
        atualizar_graficos_solver()

    def aplicar_diametro_sugerido() -> None:
        rs: ResultadoSolverDiametro | None = estado["resultado_solver"]
        if rs is None:
            ui.notify("Execute um dimensionamento válido primeiro.", type="warning")
            return
        d_val = round(rs.diametro_sugerido_mm, 2)
        in_furo.value = d_val
        inp_nome.value = f"Solver Ø{_fmt_pt(d_val, 1)} mm"
        executar_ui(notificar_erro=False)
        ui.notify(f"Ø {d_val:.2f} mm aplicado ao simulador principal!", type="positive")

    def fixar_solver_comparacao() -> None:
        rs: ResultadoSolverDiametro | None = estado["resultado_solver"]
        if rs is None:
            ui.notify("Execute um dimensionamento válido primeiro.", type="warning")
            return
        nome_base = f"Solver Ø{_fmt_pt(rs.diametro_sugerido_mm, 1)} mm"
        nomes_existentes = {c.nome for c in estado["cenarios"]}
        nome = nome_base
        contador = 2
        while nome in nomes_existentes:
            nome = f"{nome_base} ({contador})"
            contador += 1
        estado["cenarios"].append(CenarioSalvo(nome=nome, resultado=rs.simulacao_sugerida))
        atualizar_aba_comparacao()
        ui.notify(f"Cenário '{nome}' fixado para comparação.", type="positive")

    def baixar_solver(formato: str) -> None:
        rs: ResultadoSolverDiametro | None = estado["resultado_solver"]
        if rs is None:
            ui.notify("Execute um dimensionamento válido para exportar.", type="warning")
            return
        if not TEM_MATPLOTLIB:
            ui.notify("Instale matplotlib para exportar o relatório do solver.", type="negative")
            return
        slug = _nome_arquivo_seguro(inp_nome.value or "panela")
        mime = {
            "png": "image/png",
            "svg": "image/svg+xml",
            "pdf": "application/pdf",
        }[formato]
        try:
            conteudo = gerar_solver_matplotlib(
                rs,
                nome_cenario=(inp_nome.value or "Panela"),
                formato=formato,
                dpi=300,
            )
            ui.download.content(conteudo, f"solver_diametro_{slug}.{formato}", media_type=mime)
        except Exception as exc:
            ui.notify(f"Erro ao gerar {formato.upper()}: {exc}", type="negative")

    def executar_ui(notificar_erro: bool = False) -> None:
        geo, op, cfg = coletar_objetos()
        diag, _ = validar_cenario(geo, op, cfg)
        if not diag.valido:
            renderizar_feedback(diag.erros, diag.alertas)
            if notificar_erro:
                ui.notify("Existem parâmetros inválidos.", type="negative")
            return

        try:
            res = executar_simulacao(geo, op, cfg)
        except (ValueError, RuntimeError) as exc:
            renderizar_feedback([str(exc)], [])
            if notificar_erro:
                ui.notify(str(exc), type="negative")
            return

        estado["resultado"] = res
        renderizar_feedback([], res.validacao.alertas)
        r = res.resumo

        kpi_tempo_v.set_text(f"{_fmt_pt(r.tempo_total_min, 2)} min")
        kpi_tempo_s.set_text(f"{_fmt_pt(r.tempo_total_s, 1)} s ({r.metodo_utilizado})")
        kpi_vazao_v.set_text(f"{_fmt_pt(r.vazao_inicial_t_min, 2)} -> {_fmt_pt(r.vazao_final_t_min, 2)}")
        kpi_vazao_s.set_text(f"t/min | média {_fmt_pt(r.vazao_media_t_min, 2)} t/min")
        kpi_massa_v.set_text(f"{_fmt_pt(r.massa_drenada_t, 2)} t")
        kpi_massa_s.set_text(f"Cap. {_fmt_pt(r.capacidade_maxima_t, 1)} t ({_fmt_pt(r.capacidade_maxima_m3, 1)} m³)")
        kpi_borda_v.set_text(f"{_fmt_pt(r.borda_livre_m, 2)} m")
        kpi_borda_s.set_text(f"z0 {_fmt_pt(r.nivel_inicial_m, 2)} -> zf {_fmt_pt(r.nivel_final_m, 2)} m")
        kpi_jato_v.set_text(f"{_fmt_pt(r.velocidade_jato_inicial_m_s, 2)} m/s")
        kpi_jato_s.set_text(f"fim {_fmt_pt(r.velocidade_jato_final_m_s, 2)} m/s | d/D={_fmt_pt(r.razao_furo_fundo, 3)}")

        lbl_meta.set_text(
            f"Macrogeometria troncocônica idealizada (face quente, fundo plano, parede linear). "
            f"Tempo analítico exato: {_fmt_pt(r.tempo_analitico_s, 3)} s | "
            f"Diferença do método atual: {r.erro_numerico_vs_analitico_s:+.4f} s "
            f"({r.erro_numerico_vs_analitico_pct:+.4f}%). "
            f"Passos: {r.passos_calculados} | Pontos gerados: {r.pontos_registrados}. "
            "Não modela abertura parcial de Slide Gate, desgaste do furo, vórtice nem escória."
        )

        atualizar_graficos_e_corte()

        linhas_tab = _montar_linhas_tabela(res, max_linhas=1000)
        tabela_dados.rows = linhas_tab
        tabela_dados.update()
        if len(res.serie) > len(linhas_tab):
            lbl_info_tab.set_text(
                f"Exibindo {len(linhas_tab)} pontos reamostrados de {len(res.serie)} "
                "(o download CSV exporta a série completa)."
            )
        else:
            lbl_info_tab.set_text(f"Exibindo todos os {len(linhas_tab)} pontos da série.")
        executar_solver_ui(notificar_erro=False)

    def ao_alterar_input(_=None) -> None:
        if switch_auto.value:
            executar_ui(notificar_erro=False)

    def ao_mudar_modo_inicio(_=None) -> None:
        usar_massa = in_modo_ini.value == "massa"
        in_z0.set_visibility(not usar_massa)
        in_m0.set_visibility(usar_massa)
        ao_alterar_input()

    def ao_mudar_metodo(_=None) -> None:
        in_dt.set_visibility(in_metodo.value == "numerico")
        ao_alterar_input()

    def salvar_cenario_comparacao() -> None:
        res: ResultadoSimulacao | None = estado["resultado"]
        if res is None:
            ui.notify("Execute uma simulação válida antes de adicionar.", type="warning")
            return
        nome_base = (inp_nome.value or "").strip() or f"Ø{res.operacao.diametro_furo_mm:.0f} mm"
        nomes_existentes = {c.nome for c in estado["cenarios"]}
        nome = nome_base
        contador = 2
        while nome in nomes_existentes:
            nome = f"{nome_base} ({contador})"
            contador += 1
        estado["cenarios"].append(CenarioSalvo(nome=nome, resultado=res))
        atualizar_aba_comparacao()
        ui.notify(f"Cenário '{nome}' fixado para comparação.", type="positive")

    def limpar_comparacao() -> None:
        estado["cenarios"].clear()
        atualizar_aba_comparacao()
        ui.notify("Lista de comparação limpa.", type="info")

    def baixar_painel(formato: str) -> None:
        res: ResultadoSimulacao | None = estado["resultado"]
        if res is None:
            ui.notify("Nenhuma simulação válida para exportar.", type="warning")
            return
        if not TEM_MATPLOTLIB:
            ui.notify("Instale matplotlib para exportar relatórios em 300 DPI / SVG / PDF.", type="negative")
            return
        slug = _nome_arquivo_seguro(inp_nome.value or "panela")
        mime = {
            "png": "image/png",
            "svg": "image/svg+xml",
            "pdf": "application/pdf",
        }[formato]
        try:
            conteudo = gerar_relatorio_matplotlib(
                res,
                nome_cenario=(inp_nome.value or "Panela"),
                formato=formato,
                dpi=300,
                inverter_x_nivel=bool(estado["inverter_x"]),
            )
            ui.download.content(conteudo, f"relatorio_{slug}.{formato}", media_type=mime)
        except Exception as exc:
            ui.notify(f"Erro ao gerar {formato.upper()}: {exc}", type="negative")

    def baixar_comparacao_png() -> None:
        cenarios: list[CenarioSalvo] = estado["cenarios"]
        if not cenarios:
            ui.notify("Adicione ao menos um cenário para exportar.", type="warning")
            return
        if not TEM_MATPLOTLIB:
            ui.notify("Instale matplotlib para exportar a comparação em PNG.", type="negative")
            return
        try:
            conteudo = gerar_comparacao_matplotlib(
                cenarios,
                formato="png",
                dpi=300,
                inverter_x_nivel=bool(estado["inverter_x"]),
            )
            ui.download.content(conteudo, "comparacao_cenarios_panela.png", media_type="image/png")
        except Exception as exc:
            ui.notify(f"Erro ao gerar PNG: {exc}", type="negative")

    def baixar_corte_svg() -> None:
        res: ResultadoSimulacao | None = estado["resultado"]
        if res is None:
            ui.notify("Nenhuma simulação válida para exportar.", type="warning")
            return
        slug = _nome_arquivo_seguro(inp_nome.value or "panela")
        svg = gerar_svg_corte_panela(
            res.geometria,
            res.resumo.nivel_inicial_m,
            res.resumo.nivel_final_m,
            res.operacao.diametro_furo_mm,
            dark=False,
        )
        ui.download.content(svg.encode("utf-8"), f"corte_panela_{slug}.svg", media_type="image/svg+xml")

    def baixar_csv(pt_br: bool = True) -> None:
        res: ResultadoSimulacao | None = estado["resultado"]
        if res is None:
            ui.notify("Nenhuma simulação válida para exportar.", type="warning")
            return
        slug = _nome_arquivo_seguro(inp_nome.value or "panela")
        sep, dec, sufixo = (";", ",", "ptbr") if pt_br else (",", ".", "padrao")
        conteudo = gerar_csv_bytes(res, separador=sep, decimal=dec)
        ui.download.content(conteudo, f"drenagem_{slug}_{sufixo}.csv", media_type="text/csv; charset=utf-8")

    # Conecta eventos
    for controle in (in_d_inf, in_d_sup, in_alt, in_off, in_z0, in_m0, in_zf, in_furo, in_cd, in_rho, in_dt, in_reg):
        controle.on_value_change(ao_alterar_input)
    in_modo_ini.on_value_change(ao_mudar_modo_inicio)
    in_metodo.on_value_change(ao_mudar_metodo)
    def ao_mudar_inverter_x(e: Any) -> None:
        val = bool(e.value)
        if estado["inverter_x"] == val:
            return
        estado["inverter_x"] = val
        if switch_inv_x_curva.value != val:
            switch_inv_x_curva.value = val
        if switch_inv_x_comp.value != val:
            switch_inv_x_comp.value = val
        atualizar_graficos_e_corte()

    for ctrl_sol in (in_sol_massa, in_sol_tempo, in_sol_qmin, in_sol_passo, in_sol_ref):
        ctrl_sol.on_value_change(lambda _: executar_solver_ui(notificar_erro=False))
    btn_sol_calc.on_click(lambda: executar_solver_ui(notificar_erro=True))
    btn_sol_aplicar.on_click(aplicar_diametro_sugerido)
    btn_sol_comp.on_click(fixar_solver_comparacao)
    btn_sol_png.on_click(lambda: baixar_solver("png"))
    btn_sol_svg.on_click(lambda: baixar_solver("svg"))
    btn_sol_pdf.on_click(lambda: baixar_solver("pdf"))

    in_metrica_comp.on_value_change(lambda _: atualizar_aba_comparacao())
    switch_inv_x_curva.on_value_change(ao_mudar_inverter_x)
    switch_inv_x_comp.on_value_change(ao_mudar_inverter_x)
    switch_dark.on_value_change(lambda _: atualizar_graficos_e_corte())

    btn_simular.on_click(lambda: executar_ui(notificar_erro=True))
    btn_fixar.on_click(salvar_cenario_comparacao)
    btn_comp_add.on_click(salvar_cenario_comparacao)
    btn_comp_clear.on_click(limpar_comparacao)
    btn_comp_png.on_click(baixar_comparacao_png)

    btn_exp_png.on_click(lambda: baixar_painel("png"))
    btn_exp_svg.on_click(lambda: baixar_painel("svg"))
    btn_exp_pdf.on_click(lambda: baixar_painel("pdf"))
    btn_exp_corte.on_click(baixar_corte_svg)
    btn_exp_csv_pt.on_click(lambda: baixar_csv(pt_br=True))
    btn_exp_csv_std.on_click(lambda: baixar_csv(pt_br=False))
    btn_tab_csv_pt.on_click(lambda: baixar_csv(pt_br=True))
    btn_tab_csv_std.on_click(lambda: baixar_csv(pt_br=False))

    # Execucao inicial
    executar_ui(notificar_erro=False)


def _construir_parser_app() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        description="Interface NiceGUI do simulador de drenagem de panela (v0.3.0).",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    ap.add_argument("--host", default="127.0.0.1", help="Endereço local de bind.")
    ap.add_argument("--port", type=int, default=None, help="Porta HTTP local (padrão: 8080; livre automática em --native).")
    ap.add_argument(
        "--native",
        action="store_true",
        help="Tenta abrir em janela nativa (requer WebView2 / pywebview).",
    )
    ap.add_argument(
        "--no-show",
        action="store_true",
        help="Não abre o navegador automaticamente ao iniciar.",
    )
    return ap


if __name__ in {"__main__", "__mp_main__"}:
    args = _construir_parser_app().parse_args()
    run_kwargs: dict[str, Any] = {
        "title": "Simulador de Drenagem de Panela",
        "host": args.host,
        "reload": False,
        "show": False if (args.native or args.no_show) else True,
        "native": args.native,
        "window_size": (1320, 820) if args.native else None,
    }
    if args.port is not None:
        run_kwargs["port"] = args.port
    elif not args.native:
        run_kwargs["port"] = 8080
    ui.run(**run_kwargs)
