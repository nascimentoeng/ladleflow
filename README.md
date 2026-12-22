# LadleFlow

Simulador de vazão e drenagem de uma panela siderúrgica modelada como um tronco de cone circular.

O projeto calcula nível, volume, massa, vazão mássica, velocidade do jato e tempo de drenagem.
Também inclui integração numérica, solução analítica e um solver para dimensionamento do diâmetro efetivo do furo.

## Funcionalidades

- cálculo analítico da drenagem;
- integração numérica pelo método de Heun;
- interface web com NiceGUI;
- gráficos de vazão, nível e massa;
- comparação de cenários;
- solver de diâmetro mínimo;
- exportação CSV, PNG, SVG e PDF;
- modo claro e modo escuro.

## Instalação

Requisitos:

- Python 3.10 ou superior;
- NiceGUI;
- Matplotlib.

```powershell
python -m venv .venv
.venv\Scripts\activate
python -m pip install -r requirements.txt
```

## Interface web

```powershell
python app.py
```

Por padrão, a interface fica disponível em `http://127.0.0.1:8080`.

Opções adicionais:

```powershell
python app.py --host 127.0.0.1 --port 8080
python app.py --no-show
python app.py --native
```

## Linha de comando

```powershell
python simulador_panela_v2.py
```

Exemplo personalizado:

```powershell
python simulador_panela_v2.py `
  --diametro-inferior-m 2.5 `
  --diametro-superior-m 3.0 `
  --altura-interna-m 3.5 `
  --nivel-inicial-m 3.0 `
  --nivel-final-m 0.0 `
  --offset-saida-m 0.4 `
  --densidade-t-m3 7.0 `
  --diametro-furo-mm 50 `
  --cd 0.93 `
  --metodo analitico `
  --csv resultado.csv
```

Veja todas as opções:

```powershell
python simulador_panela_v2.py --help
```

## Solver de diâmetro

```powershell
python simulador_panela_v2.py `
  --solver-diametro `
  --massa-distribuidor-t 40 `
  --tempo-enchimento-min 5 `
  --vazao-minima-t-min 3 `
  --ref-vazao-min offset_z0 `
  --passo-comercial-mm 5 `
  --csv resultado_solver.csv
```

## Limitação

Os parâmetros padrão são ilustrativos. O modelo não foi calibrado com dados reais
da planta e não deve ser usado isoladamente para decisões operacionais de segurança.

Consulte [DOCUMENTACAO_SIMULADOR.md](DOCUMENTACAO_SIMULADOR.md) para equações,
hipóteses, validações e detalhes do solver.
