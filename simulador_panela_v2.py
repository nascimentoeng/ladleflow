"""Simulador de vazao e drenagem de panela siderurgica troncoconica (v0.3).

Sem dependencias externas (Python 3.10+).
Nucleo desacoplado da CLI para integracao direta com interfaces como Streamlit.
"""
from __future__ import annotations

import argparse
import csv
import math
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, TextIO

G: float = 9.81
PRESSAO_ATM_PA: float = 101_325.0
TOL_NIVEL_M: float = 1e-12
TOL_RAIZ_M: float = 1e-12
LIMITE_PASSOS_NUMERICOS: int = 2_000_000

MetodoIntegracao = Literal["analitico", "numerico"]
ReferenciaVazaoMin = Literal["offset_z0", "nivel_final"]
RestricaoDominante = Literal["enchimento", "vazao_minima", "empate"]


@dataclass(slots=True)
class GeometriaPanela:
    """Dimensoes internas efetivas (face quente do refratario) de tronco de cone."""

    diametro_inferior_m: float = 2.5
    diametro_superior_m: float = 3.0
    altura_interna_m: float = 3.5
    offset_saida_m: float = 0.4

    @property
    def raio_inferior_m(self) -> float:
        return self.diametro_inferior_m / 2.0

    @property
    def inclinacao_raio(self) -> float:
        """Coeficiente b = dr/dz (m/m)."""
        return (self.diametro_superior_m - self.diametro_inferior_m) / (
            2.0 * self.altura_interna_m
        )

    def raio(self, z_m: float) -> float:
        return self.raio_inferior_m + self.inclinacao_raio * z_m

    def area_horizontal(self, z_m: float) -> float:
        r = self.raio(z_m)
        return math.pi * r * r

    def volume(self, z_m: float) -> float:
        """Volume geometrico abaixo do nivel z_m (integracao analitica)."""
        a = self.raio_inferior_m
        b = self.inclinacao_raio
        return math.pi * (a * a * z_m + a * b * z_m * z_m + (b * b * z_m**3) / 3.0)

    @property
    def capacidade_volumetrica_m3(self) -> float:
        return self.volume(self.altura_interna_m)

    def altura_por_volume(self, volume_m3: float) -> float:
        """Inverte V(z) por bissecao (monotonica estrita para diametros > 0)."""
        v_max = self.capacidade_volumetrica_m3
        if volume_m3 < 0.0 or volume_m3 > v_max + 1e-12:
            raise ValueError(
                f"Volume {volume_m3:.4f} m3 fora da faixa [0, {v_max:.4f}] m3."
            )
        if volume_m3 == 0.0:
            return 0.0
        if volume_m3 >= v_max:
            return self.altura_interna_m

        lo, hi = 0.0, self.altura_interna_m
        for _ in range(100):
            mid = 0.5 * (lo + hi)
            if self.volume(mid) < volume_m3:
                lo = mid
            else:
                hi = mid
            if hi - lo <= TOL_RAIZ_M:
                break
        return 0.5 * (lo + hi)


@dataclass(slots=True)
class ParametrosOperacao:
    """Propriedades do fluido, saida hidraulica e niveis operacionais.

    Informe nivel_inicial_m OU massa_inicial_t (nao ambos).
    """

    densidade_t_m3: float = 7.0
    diametro_furo_mm: float = 50.0
    cd: float = 0.93
    nivel_inicial_m: float | None = 3.5
    massa_inicial_t: float | None = None
    nivel_final_m: float = 0.0

    @property
    def diametro_furo_m(self) -> float:
        return self.diametro_furo_mm / 1000.0

    @property
    def area_furo_m2(self) -> float:
        d = self.diametro_furo_m
        return math.pi * d * d / 4.0


@dataclass(slots=True)
class ConfigSimulacao:
    """Configuracao numerica e de amostragem."""

    metodo: MetodoIntegracao = "analitico"
    passo_integracao_s: float = 1.0
    passo_registro_s: float = 1.0
    max_pontos_saida: int | None = None


@dataclass(slots=True)
class DiagnosticoValidacao:
    """Validacao em dois niveis para uso direto em UI (ex.: Streamlit)."""

    erros: list[str] = field(default_factory=list)
    alertas: list[str] = field(default_factory=list)

    @property
    def valido(self) -> bool:
        return not self.erros


@dataclass(slots=True)
class PontoSimulacao:
    """Um instante registrado da drenagem."""

    tempo_s: float
    nivel_m: float
    altura_ferrostatica_m: float
    volume_restante_m3: float
    massa_restante_t: float
    vazao_t_min: float
    velocidade_jato_m_s: float

    def to_dict(self) -> dict[str, float]:
        return {
            "tempo_s": self.tempo_s,
            "nivel_m": self.nivel_m,
            "altura_ferrostatica_m": self.altura_ferrostatica_m,
            "volume_restante_m3": self.volume_restante_m3,
            "massa_restante_t": self.massa_restante_t,
            "vazao_t_min": self.vazao_t_min,
            "velocidade_jato_m_s": self.velocidade_jato_m_s,
        }


@dataclass(slots=True)
class ResumoSimulacao:
    """Indicadores consolidados (KPIs) prontos para CLI e dashboards."""

    metodo_utilizado: str
    capacidade_maxima_m3: float
    capacidade_maxima_t: float
    volume_inicial_m3: float
    volume_final_m3: float
    volume_drenado_m3: float
    massa_inicial_t: float
    massa_final_t: float
    massa_drenada_t: float
    nivel_inicial_m: float
    nivel_final_m: float
    borda_livre_m: float
    vazao_inicial_t_min: float
    vazao_final_t_min: float
    vazao_media_t_min: float
    velocidade_jato_inicial_m_s: float
    velocidade_jato_final_m_s: float
    tempo_total_s: float
    tempo_total_min: float
    tempo_analitico_s: float
    erro_numerico_vs_analitico_s: float
    erro_numerico_vs_analitico_pct: float
    razao_furo_fundo: float
    passos_calculados: int
    pontos_registrados: int


@dataclass(slots=True)
class ResultadoSimulacao:
    """Saida completa de executar_simulacao()."""

    geometria: GeometriaPanela
    operacao: ParametrosOperacao
    config: ConfigSimulacao
    validacao: DiagnosticoValidacao
    resumo: ResumoSimulacao
    serie: list[PontoSimulacao]

    def reamostrar(self, max_pontos: int = 500) -> list[PontoSimulacao]:
        """Subamostra uniformemente mantendo sempre primeiro e ultimo ponto."""
        if max_pontos < 2:
            raise ValueError("max_pontos deve ser >= 2.")
        n = len(self.serie)
        if n <= max_pontos:
            return list(self.serie)
        indices = [round(i * (n - 1) / (max_pontos - 1)) for i in range(max_pontos)]
        indices_unicos = list(dict.fromkeys(indices))
        return [self.serie[idx] for idx in indices_unicos]

    def salvar_csv(
        self,
        caminho: str | Path,
        separador: str = ",",
        decimal: str = ".",
        sobrescrever: bool = True,
    ) -> Path:
        """Exporta a serie temporal para CSV (compativel com Excel PT-BR via ';' e ',')."""
        destino = Path(caminho)
        if destino.exists() and not sobrescrever:
            raise FileExistsError(
                f"Arquivo ja existe: {destino}. Remova --nao-sobrescrever para substituir."
            )
        if not self.serie:
            raise ValueError("Serie vazia; nada para exportar.")
        colunas = list(self.serie[0].to_dict().keys())

        def fmt(valor: float) -> str:
            texto = f"{valor:.10g}"
            return texto.replace(".", decimal) if decimal != "." else texto

        with destino.open("w", newline="", encoding="utf-8-sig") as f:
            writer = csv.writer(f, delimiter=separador)
            writer.writerow(colunas)
            for ponto in self.serie:
                d = ponto.to_dict()
                writer.writerow([fmt(d[col]) for col in colunas])
        return destino


def _positivo_finito(valor: float | None) -> bool:
    return valor is not None and math.isfinite(valor) and valor > 0.0


def _nao_negativo_finito(valor: float | None) -> bool:
    return valor is not None and math.isfinite(valor) and valor >= 0.0


def validar_cenario(
    geometria: GeometriaPanela,
    operacao: ParametrosOperacao,
    config: ConfigSimulacao | None = None,
) -> tuple[DiagnosticoValidacao, float | None]:
    """Valida entradas retornando todos os erros e alertas + nivel inicial resolvido."""
    cfg = config or ConfigSimulacao()
    diag = DiagnosticoValidacao()

    geo_ok = True
    for nome, val in (
        ("diametro_inferior_m", geometria.diametro_inferior_m),
        ("diametro_superior_m", geometria.diametro_superior_m),
        ("altura_interna_m", geometria.altura_interna_m),
    ):
        if not _positivo_finito(val):
            diag.erros.append(f"{nome} deve ser positivo e finito.")
            geo_ok = False

    if not _nao_negativo_finito(geometria.offset_saida_m):
        diag.erros.append("offset_saida_m deve ser nao negativo e finito.")

    dens_ok = _positivo_finito(operacao.densidade_t_m3)
    if not dens_ok:
        diag.erros.append("densidade_t_m3 deve ser positiva e finita.")

    furo_ok = _positivo_finito(operacao.diametro_furo_mm)
    if not furo_ok:
        diag.erros.append("diametro_furo_mm deve ser positivo e finito.")

    if not (math.isfinite(operacao.cd) and 0.0 < operacao.cd <= 1.0):
        diag.erros.append("cd deve ser finito e estar no intervalo (0, 1].")

    if not _nao_negativo_finito(operacao.nivel_final_m):
        diag.erros.append("nivel_final_m deve ser nao negativo e finito.")

    if cfg.metodo not in ("analitico", "numerico"):
        diag.erros.append("metodo deve ser 'analitico' ou 'numerico'.")
    if not _positivo_finito(cfg.passo_integracao_s):
        diag.erros.append("passo_integracao_s deve ser positivo e finito.")
    if not _positivo_finito(cfg.passo_registro_s):
        diag.erros.append("passo_registro_s deve ser positivo e finito.")
    if cfg.max_pontos_saida is not None and cfg.max_pontos_saida < 2:
        diag.erros.append("max_pontos_saida deve ser >= 2 quando especificado.")

    nivel_ini: float | None = None
    tem_nivel = operacao.nivel_inicial_m is not None
    tem_massa = operacao.massa_inicial_t is not None
    if tem_nivel and tem_massa:
        diag.erros.append("Informe apenas nivel_inicial_m OU massa_inicial_t, nao ambos.")
    elif not tem_nivel and not tem_massa:
        diag.erros.append("Informe nivel_inicial_m ou massa_inicial_t.")
    elif tem_nivel:
        if not _positivo_finito(operacao.nivel_inicial_m):
            diag.erros.append("nivel_inicial_m deve ser positivo e finito.")
        else:
            nivel_ini = operacao.nivel_inicial_m
    else:
        if not _positivo_finito(operacao.massa_inicial_t):
            diag.erros.append("massa_inicial_t deve ser positiva e finita.")
        elif geo_ok and dens_ok:
            cap_t = geometria.capacidade_volumetrica_m3 * operacao.densidade_t_m3
            vol_req = operacao.massa_inicial_t / operacao.densidade_t_m3
            if operacao.massa_inicial_t > cap_t + 1e-9:
                diag.erros.append(
                    f"massa_inicial_t ({operacao.massa_inicial_t:.2f} t) excede a "
                    f"capacidade geometrica da panela ({cap_t:.2f} t)."
                )
            else:
                nivel_ini = geometria.altura_por_volume(
                    min(vol_req, geometria.capacidade_volumetrica_m3)
                )

    if geo_ok and nivel_ini is not None and _nao_negativo_finito(operacao.nivel_final_m):
        if nivel_ini > geometria.altura_interna_m + 1e-12:
            diag.erros.append(
                f"nivel_inicial_m ({nivel_ini:.3f} m) excede altura_interna_m "
                f"({geometria.altura_interna_m:.3f} m)."
            )
        if not (operacao.nivel_final_m < nivel_ini):
            diag.erros.append(
                f"nivel_final_m ({operacao.nivel_final_m:.3f} m) deve ser menor que "
                f"nivel_inicial_m ({nivel_ini:.3f} m)."
            )

    if geo_ok and furo_ok:
        d_furo_m = operacao.diametro_furo_m
        if d_furo_m >= geometria.diametro_inferior_m:
            diag.erros.append(
                f"diametro_furo_mm ({operacao.diametro_furo_mm:.1f} mm) deve ser menor "
                f"que diametro_inferior_m ({geometria.diametro_inferior_m * 1000:.1f} mm)."
            )
        else:
            razao = d_furo_m / geometria.diametro_inferior_m
            if razao > 0.20:
                erro_vel_pct = (1.0 / math.sqrt(1.0 - razao**4) - 1.0) * 100.0
                diag.alertas.append(
                    f"Razao d_furo/D_inferior = {razao:.3f} (> 0,20): "
                    f"Torricelli simples desconsidera velocidade de aproximacao "
                    f"(~{erro_vel_pct:.2f}% de diferenca teorica na vazao)."
                )

    if geo_ok and geometria.diametro_superior_m < geometria.diametro_inferior_m:
        diag.alertas.append(
            "Panela em cone invertido (D_superior < D_inferior). "
            "Confirme se os diametros nao foram trocados."
        )

    if dens_ok and not (5.0 <= operacao.densidade_t_m3 <= 9.0):
        diag.alertas.append(
            f"Densidade {operacao.densidade_t_m3:.2f} t/m3 fora da faixa tipica "
            "para aco liquido (6,8 a 7,2 t/m3)."
        )

    if math.isfinite(operacao.cd) and 0.85 < operacao.cd <= 1.0:
        diag.alertas.append(
            f"Cd = {operacao.cd:.2f} acima de 0,85: em orificio de borda fina espera-se "
            "~0,60-0,65; valores altos pressupoem bocal convergente ou fator calibrado."
        )

    if dens_ok and _nao_negativo_finito(geometria.offset_saida_m):
        limite_sifao_m = PRESSAO_ATM_PA / (operacao.densidade_t_m3 * 1000.0 * G)
        if geometria.offset_saida_m > limite_sifao_m:
            diag.alertas.append(
                f"offset_saida_m ({geometria.offset_saida_m:.2f} m) acima da coluna "
                f"barometrica do fluido (~{limite_sifao_m:.2f} m a 1 atm). Se representar "
                "coluna submersa/sifao, ha risco de quebra de vacuo ou entrada de ar."
            )

    if geo_ok and nivel_ini is not None and not diag.erros:
        borda_livre = geometria.altura_interna_m - nivel_ini
        if borda_livre < 0.10:
            diag.alertas.append(
                f"Borda livre reduzida ({borda_livre:.2f} m): verifique folga para "
                "escoria, movimentacao e respingos."
            )

    if _nao_negativo_finito(operacao.nivel_final_m) and operacao.nivel_final_m < 0.10:
        diag.alertas.append(
            f"nivel_final_m ({operacao.nivel_final_m:.2f} m) proximo ou igual ao fundo: "
            "o modelo nao inclui vortice, arraste de escoria nem pe de aco residual (heel)."
        )

    if geo_ok and geometria.offset_saida_m == 0.0 and operacao.nivel_final_m == 0.0:
        diag.alertas.append(
            "Com offset_saida_m = 0 e nivel_final_m = 0, a vazao tende a zero no final; "
            "o metodo analitico evita o efeito Zeno da integracao numerica."
        )

    return diag, nivel_ini


def _k_hidraulico(operacao: ParametrosOperacao) -> float:
    return operacao.cd * operacao.area_furo_m2 * math.sqrt(2.0 * G)


def _velocidade_jato(operacao: ParametrosOperacao, h_m: float) -> float:
    return operacao.cd * math.sqrt(2.0 * G * max(h_m, 0.0))


def _vazao_volumetrica_m3_s(
    geometria: GeometriaPanela, operacao: ParametrosOperacao, z_m: float
) -> float:
    h = max(z_m + geometria.offset_saida_m, 0.0)
    return _k_hidraulico(operacao) * math.sqrt(h)


def _primitiva_tempo(u: float, c0: float, b: float, k: float) -> float:
    """F(u) tal que t(z0 -> z) = F(sqrt(z0+e)) - F(sqrt(z+e))."""
    return (2.0 * math.pi / k) * (
        c0 * c0 * u + (2.0 * c0 * b / 3.0) * u**3 + (b * b / 5.0) * u**5
    )


def _derivada_primitiva_tempo(u: float, c0: float, b: float, k: float) -> float:
    r = c0 + b * u * u
    return (2.0 * math.pi / k) * r * r


def tempo_drenagem_exato(
    geometria: GeometriaPanela,
    operacao: ParametrosOperacao,
    z_inicial_m: float,
    z_final_m: float,
) -> float:
    """Solucao analitica fechada para Cd, rho, d e parede linear constantes."""
    e = geometria.offset_saida_m
    a = geometria.raio_inferior_m
    b = geometria.inclinacao_raio
    c0 = a - b * e
    k = _k_hidraulico(operacao)
    u0 = math.sqrt(max(z_inicial_m + e, 0.0))
    uf = math.sqrt(max(z_final_m + e, 0.0))
    return _primitiva_tempo(u0, c0, b, k) - _primitiva_tempo(uf, c0, b, k)


def _nivel_exato_em_t(
    t_s: float,
    t_total_s: float,
    f_u0: float,
    u_lo: float,
    u_hi: float,
    e: float,
    c0: float,
    b: float,
    k: float,
    z_final_m: float,
    z_inicial_m: float,
) -> float:
    """Inverte F(u) = F(u0) - t por Newton-Raphson protegido por bissecao."""
    if t_s <= 0.0:
        return z_inicial_m
    if t_s >= t_total_s:
        return z_final_m

    alvo = f_u0 - t_s
    lo, hi = u_lo, u_hi
    u = hi - (hi - lo) * (t_s / t_total_s)

    for _ in range(80):
        g = _primitiva_tempo(u, c0, b, k) - alvo
        if abs(g) <= 1e-13 * max(1.0, t_total_s):
            break
        if g < 0.0:
            lo = u
        else:
            hi = u

        dg = _derivada_primitiva_tempo(u, c0, b, k)
        if dg > 0.0:
            cand = u - g / dg
            u_next = cand if lo < cand < hi else 0.5 * (lo + hi)
        else:
            u_next = 0.5 * (lo + hi)

        if abs(u_next - u) <= 1e-13 * max(1.0, u):
            u = u_next
            break
        u = u_next

    z = u * u - e
    return min(z_inicial_m, max(z_final_m, z))


def _criar_ponto(
    geometria: GeometriaPanela,
    operacao: ParametrosOperacao,
    t_s: float,
    z_m: float,
) -> PontoSimulacao:
    h = z_m + geometria.offset_saida_m
    vol = geometria.volume(z_m)
    q_m3_s = _vazao_volumetrica_m3_s(geometria, operacao, z_m)
    return PontoSimulacao(
        tempo_s=t_s,
        nivel_m=z_m,
        altura_ferrostatica_m=h,
        volume_restante_m3=vol,
        massa_restante_t=operacao.densidade_t_m3 * vol,
        vazao_t_min=60.0 * operacao.densidade_t_m3 * q_m3_s,
        velocidade_jato_m_s=_velocidade_jato(operacao, h),
    )


def _simular_analitico(
    geometria: GeometriaPanela,
    operacao: ParametrosOperacao,
    config: ConfigSimulacao,
    z0: float,
    zf: float,
    t_total: float,
) -> tuple[list[PontoSimulacao], int]:
    e = geometria.offset_saida_m
    a = geometria.raio_inferior_m
    b = geometria.inclinacao_raio
    c0 = a - b * e
    k = _k_hidraulico(operacao)
    u0 = math.sqrt(max(z0 + e, 0.0))
    uf = math.sqrt(max(zf + e, 0.0))
    f_u0 = _primitiva_tempo(u0, c0, b, k)

    passo_reg = config.passo_registro_s
    if config.max_pontos_saida is not None:
        passo_min = t_total / (config.max_pontos_saida - 1)
        if passo_reg < passo_min:
            passo_reg = passo_min

    n_intervalos = max(1, math.ceil(t_total / passo_reg))
    if n_intervalos > LIMITE_PASSOS_NUMERICOS:
        raise ValueError(
            "A combinacao de tempo total e passo_registro_s geraria mais de "
            f"{LIMITE_PASSOS_NUMERICOS:,} pontos; aumente passo_registro_s."
        )

    serie: list[PontoSimulacao] = []
    for i in range(n_intervalos):
        t = min(i * passo_reg, t_total)
        z = _nivel_exato_em_t(t, t_total, f_u0, uf, u0, e, c0, b, k, zf, z0)
        serie.append(_criar_ponto(geometria, operacao, t, z))
    if t_total - serie[-1].tempo_s > 1e-12:
        serie.append(_criar_ponto(geometria, operacao, t_total, zf))
    return serie, len(serie)


def _passo_heun(
    geometria: GeometriaPanela,
    operacao: ParametrosOperacao,
    z: float,
    dt: float,
    zf: float,
) -> float:
    def dzdt(nivel: float) -> float:
        q = _vazao_volumetrica_m3_s(geometria, operacao, nivel)
        return -q / geometria.area_horizontal(nivel)

    k1 = dzdt(z)
    z_pred = max(zf, z + k1 * dt)
    k2 = dzdt(z_pred)
    return z + 0.5 * (k1 + k2) * dt


def _encontrar_dt_evento_heun(
    geometria: GeometriaPanela,
    operacao: ParametrosOperacao,
    z: float,
    dt_max: float,
    zf: float,
) -> float:
    """Encontra por bissecao o dt exato em (0, dt_max] tal que Heun(z, dt) == zf."""
    lo, hi = 0.0, dt_max
    for _ in range(60):
        mid = 0.5 * (lo + hi)
        if _passo_heun(geometria, operacao, z, mid, zf) > zf:
            lo = mid
        else:
            hi = mid
        if hi - lo <= 1e-12 * max(1.0, dt_max):
            break
    return 0.5 * (lo + hi)


def _simular_numerico(
    geometria: GeometriaPanela,
    operacao: ParametrosOperacao,
    config: ConfigSimulacao,
    z0: float,
    zf: float,
) -> tuple[list[PontoSimulacao], int]:
    """Heun (RK2) com deteccao exata de chegada em zf e desacoplamento de registro.

    Base numerica para validacao cruzada e futuras extensoes com parametros
    variaveis (abertura de Slide Gate, desgaste do furo, perfil refratario real).
    """
    z = z0
    t = 0.0
    dt_max = config.passo_integracao_s
    passo_reg = config.passo_registro_s
    proximo_registro = passo_reg
    passos = 0
    serie: list[PontoSimulacao] = [_criar_ponto(geometria, operacao, t, z)]

    while z > zf + TOL_NIVEL_M:
        q = _vazao_volumetrica_m3_s(geometria, operacao, z)
        if q <= 0.0:
            raise ValueError("Vazao nula antes de atingir nivel_final_m.")

        dzdt1 = -q / geometria.area_horizontal(z)
        dt_euler = (z - zf) / (-dzdt1)
        dt = min(dt_max, dt_euler)

        # Quando e=0 e zf=0, evita o efeito Zeno assim que o preditor de Euler toca o fundo
        if zf == 0.0 and geometria.offset_saida_m == 0.0 and z + dzdt1 * dt <= zf:
            dt_rem = tempo_drenagem_exato(geometria, operacao, z, 0.0)
            t += dt_rem
            z = zf
            passos += 1
            break

        z_new = _passo_heun(geometria, operacao, z, dt, zf)

        if z_new <= zf:
            dt_ev = _encontrar_dt_evento_heun(geometria, operacao, z, dt, zf)
            t += dt_ev
            z = zf
            passos += 1
            break

        if z_new >= z:
            raise RuntimeError("Integracao numerica sem progresso.")

        z = z_new
        t += dt
        passos += 1

        if t + 1e-12 >= proximo_registro:
            serie.append(_criar_ponto(geometria, operacao, t, z))
            while proximo_registro <= t + 1e-12:
                proximo_registro += passo_reg

        if passos > LIMITE_PASSOS_NUMERICOS:
            raise ValueError(
                f"Simulacao excedeu {LIMITE_PASSOS_NUMERICOS:,} passos; "
                "aumente passo_integracao_s."
            )

    if serie[-1].tempo_s < t or serie[-1].nivel_m > zf:
        serie.append(_criar_ponto(geometria, operacao, t, zf))

    if config.max_pontos_saida is not None and len(serie) > config.max_pontos_saida:
        n = len(serie)
        k_pts = config.max_pontos_saida
        idxs = list(dict.fromkeys(round(i * (n - 1) / (k_pts - 1)) for i in range(k_pts)))
        serie = [serie[i] for i in idxs]

    return serie, passos


def executar_simulacao(
    geometria: GeometriaPanela,
    operacao: ParametrosOperacao,
    config: ConfigSimulacao | None = None,
) -> ResultadoSimulacao:
    """Executa validacao, calculo e consolidacao de KPIs."""
    cfg = config or ConfigSimulacao()
    diag, z0 = validar_cenario(geometria, operacao, cfg)
    if not diag.valido or z0 is None:
        raise ValueError("Parametros invalidos:\n- " + "\n- ".join(diag.erros))

    zf = operacao.nivel_final_m
    t_analitico = tempo_drenagem_exato(geometria, operacao, z0, zf)

    if cfg.metodo == "analitico":
        serie, passos = _simular_analitico(geometria, operacao, cfg, z0, zf, t_analitico)
    else:
        serie, passos = _simular_numerico(geometria, operacao, cfg, z0, zf)

    inicial = serie[0]
    final = serie[-1]
    cap_m3 = geometria.capacidade_volumetrica_m3
    cap_t = cap_m3 * operacao.densidade_t_m3
    vol_dren = inicial.volume_restante_m3 - final.volume_restante_m3
    massa_dren = inicial.massa_restante_t - final.massa_restante_t
    tempo_s = final.tempo_s
    tempo_min = tempo_s / 60.0
    vazao_media = massa_dren / tempo_min if tempo_min > 0.0 else 0.0
    erro_s = tempo_s - t_analitico
    erro_pct = (erro_s / t_analitico * 100.0) if t_analitico > 0.0 else 0.0

    if cfg.metodo == "numerico" and abs(erro_pct) > 0.5:
        diag.alertas.append(
            f"Erro numerico de {erro_pct:+.2f}% em relacao a solucao analitica exata; "
            "reduza passo_integracao_s ou use --metodo analitico."
        )

    resumo = ResumoSimulacao(
        metodo_utilizado=cfg.metodo,
        capacidade_maxima_m3=cap_m3,
        capacidade_maxima_t=cap_t,
        volume_inicial_m3=inicial.volume_restante_m3,
        volume_final_m3=final.volume_restante_m3,
        volume_drenado_m3=vol_dren,
        massa_inicial_t=inicial.massa_restante_t,
        massa_final_t=final.massa_restante_t,
        massa_drenada_t=massa_dren,
        nivel_inicial_m=z0,
        nivel_final_m=zf,
        borda_livre_m=geometria.altura_interna_m - z0,
        vazao_inicial_t_min=inicial.vazao_t_min,
        vazao_final_t_min=final.vazao_t_min,
        vazao_media_t_min=vazao_media,
        velocidade_jato_inicial_m_s=inicial.velocidade_jato_m_s,
        velocidade_jato_final_m_s=final.velocidade_jato_m_s,
        tempo_total_s=tempo_s,
        tempo_total_min=tempo_min,
        tempo_analitico_s=t_analitico,
        erro_numerico_vs_analitico_s=erro_s,
        erro_numerico_vs_analitico_pct=erro_pct,
        razao_furo_fundo=operacao.diametro_furo_m / geometria.diametro_inferior_m,
        passos_calculados=passos,
        pontos_registrados=len(serie),
    )

    return ResultadoSimulacao(
        geometria=geometria,
        operacao=operacao,
        config=cfg,
        validacao=diag,
        resumo=resumo,
        serie=serie,
    )


@dataclass(slots=True)
class RequisitosSolverDiametro:
    """Restricoes para dimensionamento do menor diametro efetivo do furo."""

    massa_distribuidor_t: float = 40.0
    tempo_enchimento_min: float = 5.0
    vazao_minima_t_min: float = 3.0
    referencia_vazao_min: ReferenciaVazaoMin = "offset_z0"
    passo_comercial_mm: float | None = 5.0


@dataclass(slots=True)
class LinhaComparativoSolver:
    """Resumo comparativo de um diametro candidato avaliado pelo solver."""

    rotulo: str
    diametro_mm: float
    tempo_enchimento_min: float
    atende_enchimento: bool
    vazao_ref_t_min: float
    atende_vazao_min: bool
    vazao_apos_enchimento_t_min: float
    tempo_total_livre_min: float
    razao_furo_fundo: float


@dataclass(slots=True)
class ResultadoSolverDiametro:
    """Saida completa de resolver_diametro_minimo()."""

    geometria: GeometriaPanela
    operacao_base: ParametrosOperacao
    requisitos: RequisitosSolverDiametro
    validacao: DiagnosticoValidacao
    nivel_inicial_m: float
    nivel_final_m: float
    nivel_apos_enchimento_m: float
    nivel_ref_vazao_min_m: float
    altura_ferrostatica_ref_m: float
    massa_inicial_t: float
    massa_drenavel_t: float
    massa_apos_enchimento_t: float
    diametro_min_enchimento_mm: float
    diametro_min_vazao_mm: float
    diametro_otimo_mm: float
    diametro_sugerido_mm: float
    arredondado_comercial: bool
    restricao_dominante: RestricaoDominante
    tempo_enchimento_otimo_min: float
    tempo_enchimento_sugerido_min: float
    folga_tempo_enchimento_s: float
    vazao_ref_otimo_t_min: float
    vazao_ref_sugerido_t_min: float
    folga_vazao_min_t_min: float
    vazao_inicial_sugerido_t_min: float
    vazao_apos_enchimento_sugerido_t_min: float
    vazao_media_enchimento_sugerido_t_min: float
    razao_furo_fundo_otimo: float
    razao_furo_fundo_sugerido: float
    simulacao_sugerida: ResultadoSimulacao
    comparativo: list[LinhaComparativoSolver]


def _vazao_massica_para_diametro(
    geometria: GeometriaPanela,
    densidade_t_m3: float,
    cd: float,
    diametro_mm: float,
    z_m: float,
) -> float:
    """Vazao massica (t/min) no nivel z_m para um diametro em mm."""
    d_m = diametro_mm / 1000.0
    area = math.pi * d_m * d_m / 4.0
    h = max(z_m + geometria.offset_saida_m, 0.0)
    return 60.0 * densidade_t_m3 * cd * area * math.sqrt(2.0 * G * h)


def _diametro_para_tempo_enchimento_mm(
    geometria: GeometriaPanela,
    cd: float,
    z0: float,
    z_x: float,
    tempo_alvo_s: float,
) -> float:
    """Calcula exatamente (via integral analitica) o diametro (mm) para t(z0 -> z_x)."""
    e = geometria.offset_saida_m
    a = geometria.raio_inferior_m
    b = geometria.inclinacao_raio
    c0 = a - b * e
    u0 = math.sqrt(max(z0 + e, 0.0))
    ux = math.sqrt(max(z_x + e, 0.0))
    # Integral geometrica I = k * t (independe de d)
    integral_geom = _primitiva_tempo(u0, c0, b, 1.0) - _primitiva_tempo(ux, c0, b, 1.0)
    k_req = integral_geom / tempo_alvo_s
    d_m = math.sqrt(4.0 * k_req / (math.pi * cd * math.sqrt(2.0 * G)))
    return d_m * 1000.0


def _diametro_para_vazao_min_mm(
    geometria: GeometriaPanela,
    densidade_t_m3: float,
    cd: float,
    vazao_min_t_min: float,
    z_ref: float,
) -> float:
    """Calcula o menor diametro (mm) que entrega vazao_min_t_min em z_ref."""
    if vazao_min_t_min == 0.0:
        return 0.0
    h_ref = z_ref + geometria.offset_saida_m
    q_m3_s = vazao_min_t_min / (60.0 * densidade_t_m3)
    d_m = math.sqrt(4.0 * q_m3_s / (math.pi * cd * math.sqrt(2.0 * G * h_ref)))
    return d_m * 1000.0


def validar_solver_diametro(
    geometria: GeometriaPanela,
    operacao_base: ParametrosOperacao,
    requisitos: RequisitosSolverDiametro,
) -> tuple[DiagnosticoValidacao, float | None, float | None, float | None]:
    """Valida panela (independente de diametro_furo_mm) e restricoes do solver.

    Retorna (diagnostico, z0, z_x, z_ref).
    """
    d_dummy_mm = (
        min(50.0, geometria.diametro_inferior_m * 100.0)
        if _positivo_finito(geometria.diametro_inferior_m)
        else 10.0
    )
    op_probe = ParametrosOperacao(
        densidade_t_m3=operacao_base.densidade_t_m3,
        diametro_furo_mm=d_dummy_mm,
        cd=operacao_base.cd,
        nivel_inicial_m=operacao_base.nivel_inicial_m,
        massa_inicial_t=operacao_base.massa_inicial_t,
        nivel_final_m=operacao_base.nivel_final_m,
    )
    diag_base, z0 = validar_cenario(geometria, op_probe, ConfigSimulacao())
    diag = DiagnosticoValidacao(erros=list(diag_base.erros))
    for al in diag_base.alertas:
        if "Razao d_furo/D_inferior" not in al:
            diag.alertas.append(al)

    if not _positivo_finito(requisitos.massa_distribuidor_t):
        diag.erros.append("massa_distribuidor_t deve ser positiva e finita.")
    if not _positivo_finito(requisitos.tempo_enchimento_min):
        diag.erros.append("tempo_enchimento_min deve ser positivo e finito.")
    if not _nao_negativo_finito(requisitos.vazao_minima_t_min):
        diag.erros.append("vazao_minima_t_min deve ser nao negativa e finita.")
    if requisitos.referencia_vazao_min not in ("offset_z0", "nivel_final"):
        diag.erros.append("referencia_vazao_min deve ser 'offset_z0' ou 'nivel_final'.")
    if requisitos.passo_comercial_mm is not None and not _positivo_finito(requisitos.passo_comercial_mm):
        diag.erros.append("passo_comercial_mm deve ser positivo e finito (ou None).")

    z_x: float | None = None
    z_ref: float | None = None
    if diag.valido and z0 is not None:
        zf = operacao_base.nivel_final_m
        rho = operacao_base.densidade_t_m3
        m0 = geometria.volume(z0) * rho
        mf = geometria.volume(zf) * rho
        m_dren = m0 - mf
        if requisitos.massa_distribuidor_t > m0 + 1e-9:
            diag.erros.append(
                f"Massa para encher o distribuidor ({requisitos.massa_distribuidor_t:.2f} t) "
                f"excede a massa inicial da panela ({m0:.2f} t)."
            )
        elif requisitos.massa_distribuidor_t > m_dren + 1e-9:
            diag.erros.append(
                f"Massa para encher o distribuidor ({requisitos.massa_distribuidor_t:.2f} t) "
                f"excede a massa drenavel ate zf={zf:.2f} m ({m_dren:.2f} t). "
                "Reduza X ou abaixe nivel_final_m."
            )
        else:
            v_x = max(geometria.volume(zf), geometria.volume(z0) - requisitos.massa_distribuidor_t / rho)
            z_x = geometria.altura_por_volume(v_x)

        z_ref = 0.0 if requisitos.referencia_vazao_min == "offset_z0" else zf
        h_ref = z_ref + geometria.offset_saida_m
        if requisitos.vazao_minima_t_min > 0.0 and h_ref <= 0.0:
            diag.erros.append(
                "Com offset_saida_m = 0 e referencia em z = 0, a altura ferrostatica e nula "
                "(Q = 0 para qualquer diametro). Defina offset > 0, mude a referencia para "
                "'nivel_final' (com zf > 0) ou use vazao_minima_t_min = 0."
            )

    return diag, z0, z_x, z_ref


def resolver_diametro_minimo(
    geometria: GeometriaPanela,
    operacao_base: ParametrosOperacao,
    requisitos: RequisitosSolverDiametro,
    config: ConfigSimulacao | None = None,
) -> ResultadoSolverDiametro:
    """Resolve analiticamente o menor diametro efetivo (mm) que atende:

    1) Enchimento de ``massa_distribuidor_t`` em ate ``tempo_enchimento_min``.
    2) Vazao minima ``vazao_minima_t_min`` em z = 0 (offset) ou z = nivel_final_m.
    """
    diag, z0, z_x, z_ref = validar_solver_diametro(geometria, operacao_base, requisitos)
    if not diag.valido or z0 is None or z_x is None or z_ref is None:
        raise ValueError("Parametros invalidos para o solver:\n- " + "\n- ".join(diag.erros))

    rho = operacao_base.densidade_t_m3
    cd = operacao_base.cd
    zf = operacao_base.nivel_final_m
    h_ref = z_ref + geometria.offset_saida_m
    t_alvo_s = requisitos.tempo_enchimento_min * 60.0

    d_ench_mm = _diametro_para_tempo_enchimento_mm(geometria, cd, z0, z_x, t_alvo_s)
    d_vazao_mm = _diametro_para_vazao_min_mm(geometria, rho, cd, requisitos.vazao_minima_t_min, z_ref)

    d_otimo_mm = max(d_ench_mm, d_vazao_mm)
    if requisitos.vazao_minima_t_min == 0.0:
        dominante: RestricaoDominante = "enchimento"
    elif abs(d_ench_mm - d_vazao_mm) <= 1e-6 * max(1.0, d_otimo_mm):
        dominante = "empate"
    elif d_ench_mm > d_vazao_mm:
        dominante = "enchimento"
    else:
        dominante = "vazao_minima"

    d_max_mm = geometria.diametro_inferior_m * 1000.0
    if d_otimo_mm >= d_max_mm:
        raise ValueError(
            f"O menor diametro requerido ({d_otimo_mm:.2f} mm) e maior ou igual ao "
            f"diametro interno do fundo ({d_max_mm:.1f} mm). "
            "Relaxe o tempo de enchimento, a vazao minima ou revise geometria/offset/Cd."
        )

    arredondado = False
    d_sug_mm = d_otimo_mm
    if requisitos.passo_comercial_mm is not None and requisitos.passo_comercial_mm > 0.0:
        passo = requisitos.passo_comercial_mm
        cand = math.ceil((d_otimo_mm - 1e-9) / passo) * passo
        if cand >= d_max_mm:
            diag.alertas.append(
                f"Arredondamento comercial para {cand:.1f} mm excederia D_inferior "
                f"({d_max_mm:.1f} mm); mantido o valor exato ({d_otimo_mm:.2f} mm)."
            )
        else:
            arredondado = abs(cand - d_otimo_mm) > 1e-6
            d_sug_mm = cand

    def _avaliar_candidato(rotulo: str, d_mm: float) -> LinhaComparativoSolver:
        op_c = ParametrosOperacao(
            densidade_t_m3=rho,
            diametro_furo_mm=d_mm,
            cd=cd,
            nivel_inicial_m=z0,
            nivel_final_m=zf,
        )
        t_ench_c_min = tempo_drenagem_exato(geometria, op_c, z0, z_x) / 60.0
        q_ref_c = _vazao_massica_para_diametro(geometria, rho, cd, d_mm, z_ref)
        q_x_c = _vazao_massica_para_diametro(geometria, rho, cd, d_mm, z_x)
        t_tot_c_min = tempo_drenagem_exato(geometria, op_c, z0, zf) / 60.0
        tol_t = 1e-6 * max(1.0, requisitos.tempo_enchimento_min)
        tol_q = 1e-6 * max(1.0, requisitos.vazao_minima_t_min)
        return LinhaComparativoSolver(
            rotulo=rotulo,
            diametro_mm=d_mm,
            tempo_enchimento_min=t_ench_c_min,
            atende_enchimento=(t_ench_c_min <= requisitos.tempo_enchimento_min + tol_t),
            vazao_ref_t_min=q_ref_c,
            atende_vazao_min=(q_ref_c >= requisitos.vazao_minima_t_min - tol_q),
            vazao_apos_enchimento_t_min=q_x_c,
            tempo_total_livre_min=t_tot_c_min,
            razao_furo_fundo=(d_mm / 1000.0) / geometria.diametro_inferior_m,
        )

    comparativo: list[LinhaComparativoSolver] = [
        _avaliar_candidato("Apenas enchimento do distribuidor", d_ench_mm)
    ]
    if requisitos.vazao_minima_t_min > 0.0:
        comparativo.append(
            _avaliar_candidato(
                "Apenas vazão mínima (z=0 / offset)"
                if z_ref == 0.0
                else f"Apenas vazão mínima (zf={zf:.2f} m)",
                d_vazao_mm,
            )
        )
    comparativo.append(_avaliar_candidato("Ótimo teórico (d* mínimo)", d_otimo_mm))
    if arredondado:
        comparativo.append(
            _avaliar_candidato(
                f"Sugerido comercial ↑ ({requisitos.passo_comercial_mm:.0f} mm)",
                d_sug_mm,
            )
        )

    cfg_sim = config or ConfigSimulacao(metodo="analitico", passo_registro_s=1.0)
    op_sug = ParametrosOperacao(
        densidade_t_m3=rho,
        diametro_furo_mm=d_sug_mm,
        cd=cd,
        nivel_inicial_m=z0,
        nivel_final_m=zf,
    )
    sim_sug = executar_simulacao(geometria, op_sug, cfg_sim)
    for al in sim_sug.validacao.alertas:
        if al not in diag.alertas:
            diag.alertas.append(al)

    if requisitos.referencia_vazao_min == "offset_z0" and zf > 0.0:
        diag.alertas.append(
            f"Referência da vazão mínima está em z = 0 (somente offset e={geometria.offset_saida_m:.2f} m), "
            f"enquanto a drenagem simulada encerra em zf={zf:.2f} m."
        )

    t_ench_opt_min = tempo_drenagem_exato(
        geometria,
        ParametrosOperacao(rho, d_otimo_mm, cd, nivel_inicial_m=z0, nivel_final_m=zf),
        z0,
        z_x,
    ) / 60.0
    t_ench_sug_min = tempo_drenagem_exato(geometria, op_sug, z0, z_x) / 60.0
    q_ref_opt = _vazao_massica_para_diametro(geometria, rho, cd, d_otimo_mm, z_ref)
    q_ref_sug = _vazao_massica_para_diametro(geometria, rho, cd, d_sug_mm, z_ref)
    q_ini_sug = _vazao_massica_para_diametro(geometria, rho, cd, d_sug_mm, z0)
    q_x_sug = _vazao_massica_para_diametro(geometria, rho, cd, d_sug_mm, z_x)
    q_med_ench = (
        requisitos.massa_distribuidor_t / t_ench_sug_min
        if t_ench_sug_min > 0.0
        else 0.0
    )

    m0 = geometria.volume(z0) * rho
    mf = geometria.volume(zf) * rho
    m_x = geometria.volume(z_x) * rho

    return ResultadoSolverDiametro(
        geometria=geometria,
        operacao_base=operacao_base,
        requisitos=requisitos,
        validacao=diag,
        nivel_inicial_m=z0,
        nivel_final_m=zf,
        nivel_apos_enchimento_m=z_x,
        nivel_ref_vazao_min_m=z_ref,
        altura_ferrostatica_ref_m=h_ref,
        massa_inicial_t=m0,
        massa_drenavel_t=m0 - mf,
        massa_apos_enchimento_t=m_x,
        diametro_min_enchimento_mm=d_ench_mm,
        diametro_min_vazao_mm=d_vazao_mm,
        diametro_otimo_mm=d_otimo_mm,
        diametro_sugerido_mm=d_sug_mm,
        arredondado_comercial=arredondado,
        restricao_dominante=dominante,
        tempo_enchimento_otimo_min=t_ench_opt_min,
        tempo_enchimento_sugerido_min=t_ench_sug_min,
        folga_tempo_enchimento_s=max(0.0, (requisitos.tempo_enchimento_min - t_ench_sug_min) * 60.0),
        vazao_ref_otimo_t_min=q_ref_opt,
        vazao_ref_sugerido_t_min=q_ref_sug,
        folga_vazao_min_t_min=max(0.0, q_ref_sug - requisitos.vazao_minima_t_min),
        vazao_inicial_sugerido_t_min=q_ini_sug,
        vazao_apos_enchimento_sugerido_t_min=q_x_sug,
        vazao_media_enchimento_sugerido_t_min=q_med_ench,
        razao_furo_fundo_otimo=(d_otimo_mm / 1000.0) / geometria.diametro_inferior_m,
        razao_furo_fundo_sugerido=(d_sug_mm / 1000.0) / geometria.diametro_inferior_m,
        simulacao_sugerida=sim_sug,
        comparativo=comparativo,
    )


def curva_sensibilidade_diametro(
    resultado_solver: ResultadoSolverDiametro,
    n_pontos: int = 80,
) -> list[dict[str, float]]:
    """Gera varredura de diametros em torno de [d_ench, d_vazao, d_sug] para graficos."""
    rs = resultado_solver
    candidatos = [rs.diametro_otimo_mm, rs.diametro_sugerido_mm, rs.diametro_min_enchimento_mm]
    if rs.diametro_min_vazao_mm > 0.0:
        candidatos.append(rs.diametro_min_vazao_mm)
    d_low = max(10.0, min(candidatos) * 0.65)
    d_max_fisico = rs.geometria.diametro_inferior_m * 1000.0 * 0.95
    d_high = min(d_max_fisico, max(candidatos) * 1.40)
    if d_high <= d_low:
        d_high = d_low + 10.0

    pontos: list[dict[str, float]] = []
    rho = rs.operacao_base.densidade_t_m3
    cd = rs.operacao_base.cd
    for i in range(n_pontos):
        d_mm = d_low + (d_high - d_low) * (i / max(1, n_pontos - 1))
        op_i = ParametrosOperacao(
            densidade_t_m3=rho,
            diametro_furo_mm=d_mm,
            cd=cd,
            nivel_inicial_m=rs.nivel_inicial_m,
            nivel_final_m=rs.nivel_final_m,
        )
        t_ench_min = tempo_drenagem_exato(
            rs.geometria, op_i, rs.nivel_inicial_m, rs.nivel_apos_enchimento_m
        ) / 60.0
        q_ref = _vazao_massica_para_diametro(
            rs.geometria, rho, cd, d_mm, rs.nivel_ref_vazao_min_m
        )
        pontos.append(
            {
                "diametro_mm": d_mm,
                "tempo_enchimento_min": t_ench_min,
                "vazao_ref_t_min": q_ref,
            }
        )
    return pontos


def _construir_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        description=(
            "Simulador de vazao e drenagem de panela siderurgica troncoconica (v0.2). "
            "Valores padrao sao ilustrativos."
        ),
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )

    g_geo = ap.add_argument_group("Geometria interna da panela (face quente)")
    g_geo.add_argument(
        "--diametro-inferior-m", type=float, default=2.5,
        help="Diametro interno no fundo [m].",
    )
    g_geo.add_argument(
        "--diametro-superior-m", type=float, default=3.0,
        help="Diametro interno na boca [m].",
    )
    g_geo.add_argument(
        "--altura-interna-m", type=float, default=3.5,
        help="Altura vertical interna do fundo a boca [m].",
    )
    g_geo.add_argument(
        "--offset-saida-m", type=float, default=0.4,
        help="Distancia vertical do fundo interno ao plano hidraulico efetivo abaixo do fundo [m].",
    )

    g_op = ap.add_argument_group("Operacao e hidraulica")
    g_op.add_argument(
        "--densidade-t-m3", type=float, default=7.0,
        help="Densidade constante do aco liquido [t/m3].",
    )
    g_op.add_argument(
        "--diametro-furo-mm", type=float, default=50.0,
        help="Diametro hidraulico efetivo do furo/bocal [mm].",
    )
    g_op.add_argument(
        "--cd", type=float, default=0.93,
        help="Coeficiente de descarga efetivo (0 < Cd <= 1).",
    )
    inicio = g_op.add_mutually_exclusive_group()
    inicio.add_argument(
        "--nivel-inicial-m", type=float, default=None,
        help="Nivel inicial de aco acima do fundo [m] (padrao: 3.5 m se massa nao informada).",
    )
    inicio.add_argument(
        "--massa-inicial-t", type=float, default=None,
        help="Alternativa ao nivel: massa inicial de aco [t] (nivel resolvido pela geometria).",
    )
    g_op.add_argument(
        "--nivel-final-m", type=float, default=0.0,
        help="Nivel de aco no encerramento da simulacao [m].",
    )

    g_sim = ap.add_argument_group("Simulacao e saida")
    g_sim.add_argument(
        "--metodo", choices=("analitico", "numerico"), default="analitico",
        help="analitico (exato para parametros constantes) ou numerico (Heun com evento).",
    )
    g_sim.add_argument(
        "--passo-s", type=float, default=1.0,
        help="Passo maximo de integracao no metodo numerico [s].",
    )
    g_sim.add_argument(
        "--passo-registro-s", type=float, default=1.0,
        help="Intervalo de amostragem salvo no CSV [s].",
    )
    g_sim.add_argument(
        "--max-pontos", type=int, default=None,
        help="Limite maximo de pontos salvos no CSV (reamostragem uniforme opcional).",
    )
    g_sim.add_argument(
        "--csv", default="resultado_drenagem.csv",
        help="Caminho do arquivo CSV de saida.",
    )
    g_sim.add_argument(
        "--separador", default=",",
        help="Separador de colunas do CSV (ex.: ';' para Excel PT-BR).",
    )
    g_sim.add_argument(
        "--decimal", default=".",
        help="Separador decimal do CSV (ex.: ',' para Excel PT-BR).",
    )
    g_sim.add_argument(
        "--nao-sobrescrever", action="store_true",
        help="Interrompe se o arquivo CSV de destino ja existir.",
    )
    g_sol = ap.add_argument_group("Solver de diametro minimo (opcional)")
    g_sol.add_argument(
        "--solver-diametro", action="store_true",
        help="Resolve o menor diametro efetivo (mm) para os requisitos abaixo.",
    )
    g_sol.add_argument(
        "--massa-distribuidor-t", type=float, default=40.0,
        help="Massa X a transferir para encher o distribuidor [t].",
    )
    g_sol.add_argument(
        "--tempo-enchimento-min", type=float, default=5.0,
        help="Tempo maximo para atingir X toneladas no distribuidor [min].",
    )
    g_sol.add_argument(
        "--vazao-minima-t-min", type=float, default=3.0,
        help="Vazao minima requerida no momento de offset ou fim [t/min].",
    )
    g_sol.add_argument(
        "--ref-vazao-min", choices=("offset_z0", "nivel_final"), default="offset_z0",
        help="Onde exigir a vazao minima: z=0 (offset) ou z=nivel_final_m.",
    )
    g_sol.add_argument(
        "--passo-comercial-mm", type=float, default=5.0,
        help="Arredondamento comercial para cima [mm] (0 desativa).",
    )
    return ap


def _imprimir_resumo(res: ResultadoSimulacao, destino: Path, out: TextIO = sys.stdout) -> None:
    r = res.resumo
    print(f"Metodo: {r.metodo_utilizado}", file=out)
    print(
        f"Capacidade geometrica: {r.capacidade_maxima_m3:.2f} m3 ({r.capacidade_maxima_t:.2f} t)",
        file=out,
    )
    print(
        f"Nivel: {r.nivel_inicial_m:.3f} m -> {r.nivel_final_m:.3f} m "
        f"(borda livre: {r.borda_livre_m:.3f} m)",
        file=out,
    )
    print(
        f"Volume drenado: {r.volume_drenado_m3:.2f} m3 "
        f"({r.volume_inicial_m3:.2f} -> {r.volume_final_m3:.2f} m3)",
        file=out,
    )
    print(
        f"Massa drenada: {r.massa_drenada_t:.2f} t "
        f"({r.massa_inicial_t:.2f} -> {r.massa_final_t:.2f} t)",
        file=out,
    )
    print(
        f"Vazao: {r.vazao_inicial_t_min:.3f} -> {r.vazao_final_t_min:.3f} t/min "
        f"(media: {r.vazao_media_t_min:.3f} t/min)",
        file=out,
    )
    print(
        f"Velocidade do jato: {r.velocidade_jato_inicial_m_s:.2f} -> "
        f"{r.velocidade_jato_final_m_s:.2f} m/s (d/D_inf: {r.razao_furo_fundo:.4f})",
        file=out,
    )
    print(
        f"Tempo total: {r.tempo_total_min:.2f} min ({r.tempo_total_s:.3f} s) | "
        f"exato: {r.tempo_analitico_s:.3f} s (diff: {r.erro_numerico_vs_analitico_s:+.4f} s / "
        f"{r.erro_numerico_vs_analitico_pct:+.4f}%)",
        file=out,
    )
    print(
        f"Passos: {r.passos_calculados} | Pontos CSV: {r.pontos_registrados} | Arquivo: {destino}",
        file=out,
    )
    if res.validacao.alertas:
        print("\nAlertas operacionais:", file=out)
        for alerta in res.validacao.alertas:
            print(f"  [!] {alerta}", file=out)


def main(argv: list[str] | None = None) -> None:
    ap = _construir_parser()
    args = ap.parse_args(argv)

    nivel_ini = args.nivel_inicial_m
    if nivel_ini is None and args.massa_inicial_t is None:
        nivel_ini = 3.5

    geometria = GeometriaPanela(
        diametro_inferior_m=args.diametro_inferior_m,
        diametro_superior_m=args.diametro_superior_m,
        altura_interna_m=args.altura_interna_m,
        offset_saida_m=args.offset_saida_m,
    )
    operacao = ParametrosOperacao(
        densidade_t_m3=args.densidade_t_m3,
        diametro_furo_mm=args.diametro_furo_mm,
        cd=args.cd,
        nivel_inicial_m=nivel_ini,
        massa_inicial_t=args.massa_inicial_t,
        nivel_final_m=args.nivel_final_m,
    )
    config = ConfigSimulacao(
        metodo=args.metodo,
        passo_integracao_s=args.passo_s,
        passo_registro_s=args.passo_registro_s,
        max_pontos_saida=args.max_pontos,
    )

    if args.solver_diametro:
        requisitos = RequisitosSolverDiametro(
            massa_distribuidor_t=args.massa_distribuidor_t,
            tempo_enchimento_min=args.tempo_enchimento_min,
            vazao_minima_t_min=args.vazao_minima_t_min,
            referencia_vazao_min=args.ref_vazao_min,
            passo_comercial_mm=args.passo_comercial_mm if args.passo_comercial_mm > 0 else None,
        )
        try:
            rs = resolver_diametro_minimo(geometria, operacao, requisitos, config)
            destino = rs.simulacao_sugerida.salvar_csv(
                args.csv,
                separador=args.separador,
                decimal=args.decimal,
                sobrescrever=not args.nao_sobrescrever,
            )
        except (ValueError, FileExistsError, RuntimeError) as exc:
            ap.error(str(exc))
            return

        print("=== SOLVER DE DIAMETRO MINIMO ===")
        print(f"Restricao dominante: {rs.restricao_dominante}")
        print(f"d_min (enchimento): {rs.diametro_min_enchimento_mm:.2f} mm")
        print(f"d_min (vazao min.): {rs.diametro_min_vazao_mm:.2f} mm")
        print(f"d* otimo (teorico): {rs.diametro_otimo_mm:.2f} mm")
        print(f"d sugerido (com.):  {rs.diametro_sugerido_mm:.2f} mm")
        print(
            f"Enchimento ({rs.requisitos.massa_distribuidor_t:.1f} t -> z_X={rs.nivel_apos_enchimento_m:.3f} m): "
            f"{rs.tempo_enchimento_sugerido_min:.2f} min "
            f"(limite {rs.requisitos.tempo_enchimento_min:.2f} min, folga {rs.folga_tempo_enchimento_s:.1f} s)"
        )
        print(
            f"Vazao no ponto ref (z={rs.nivel_ref_vazao_min_m:.2f} m, h={rs.altura_ferrostatica_ref_m:.2f} m): "
            f"{rs.vazao_ref_sugerido_t_min:.3f} t/min "
            f"(min {rs.requisitos.vazao_minima_t_min:.3f} t/min, folga +{rs.folga_vazao_min_t_min:.3f} t/min)"
        )
        print(f"Vazao no inicio do throttling (z_X): {rs.vazao_apos_enchimento_sugerido_t_min:.3f} t/min")
        print()
        _imprimir_resumo(rs.simulacao_sugerida, destino)
        return

    try:
        resultado = executar_simulacao(geometria, operacao, config)
        destino = resultado.salvar_csv(
            args.csv,
            separador=args.separador,
            decimal=args.decimal,
            sobrescrever=not args.nao_sobrescrever,
        )
    except (ValueError, FileExistsError, RuntimeError) as exc:
        ap.error(str(exc))
        return

    _imprimir_resumo(resultado, destino)


if __name__ == "__main__":
    main()
