# Simulador de vazão e drenagem de panela siderúrgica

**Versão atual:** 0.3
**Tipo:** protótipo de engenharia em Python
**Arquivos principais:** `simulador_panela_v2.py`, `app.py` e esta documentação.

## Objetivo

Calcular a drenagem de uma panela sidérurgica modelada como um tronco de cone circular.
O sistema fornece:

- vazão mássica ao longo do tempo;
- nível, volume e massa restantes;
- velocidade do jato;
- tempo necessário para atingir um nível final;
- comparação de cenários;
- solução analítica fechada;
- integração numérica pelo método de Heun;
- solver do menor diâmetro efetivo do furo;
- interface web em NiceGUI;
- exportação de dados e gráficos.

Os parâmetros geométricos fornecidos pelo projeto são exemplos ilustrativos.
Não representam necessariamente uma panela real.

## Estrutura do projeto

- `simulador_panela_v2.py`: núcleo de cálculo, validações, CLI e geração de CSV.
- `app.py`: interface web com gráficos, comparação de cenários, solver e exportações.
- `DOCUMENTACAO_SIMULADOR.md`: descrição técnica do projeto.
- `requirements.txt`: dependências Python.
- `backup/`: arquivos históricos. Não são usados pela versão atual.

## Requisitos

- Python 3.10 ou superior.
- Para Python 3.11 ou superior: NiceGUI 4.x.
- Para Python 3.10: NiceGUI 3.19.x.
- Matplotlib para exportação de PNG e PDF.

Instalação das dependências a partir da pasta do projeto:

```powershell
python -m venv .venv
.venv\Scripts\activate
python -m pip install -r requirements.txt
```

## Execução

### Interface web

```powershell
python app.py
```

Por padrão, o servidor abre em `127.0.0.1:8080` e o navegador é iniciado
automaticamente.

Opções disponíveis:

```powershell
python app.py --host 127.0.0.1 --port 8080
python app.py --no-show
python app.py --native
```

O modo `--native` depende do suporte a janela nativa/WebView2 do ambiente.

### Linha de comando

Simulação com os parâmetros padrão:

```powershell
python simulador_panela_v2.py
```

Simulação personalizada:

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
  --passo-s 1 `
  --passo-registro-s 1 `
  --csv resultado.csv
```

Para consultar todas as opções:

```powershell
python simulador_panela_v2.py --help
```

## Entradas

| Parâmetro CLI | Unidade | Definição |
|---|---:|---|
| `--diametro-inferior-m` | m | Diâmetro interno no fundo |
| `--diametro-superior-m` | m | Diâmetro interno na boca |
| `--altura-interna-m` | m | Altura vertical interna |
| `--offset-saida-m` | m | Referência hidráulica efetiva abaixo do fundo |
| `--densidade-t-m3` | t/m³ | Densidade constante do aço líquido |
| `--diametro-furo-mm` | mm | Diâmetro hidráulico efetivo do furo |
| `--cd` | adimensional | Coeficiente de descarga, no intervalo `0 < Cd <= 1` |
| `--nivel-inicial-m` | m | Nível inicial medido a partir do fundo |
| `--massa-inicial-t` | t | Massa inicial; alternativa ao nível inicial |
| `--nivel-final-m` | m | Nível no qual a simulação termina |
| `--metodo` | texto | `analitico` ou `numerico` |
| `--passo-s` | s | Passo máximo no método numérico |
| `--passo-registro-s` | s | Intervalo de amostragem da série |
| `--max-pontos` | quantidade | Limite opcional de pontos no CSV |
| `--csv` | caminho | Arquivo de saída |
| `--separador` | caractere | Separador de colunas, por exemplo `,` ou `;` |
| `--decimal` | caractere | Separador decimal, por exemplo `.` ou `,` |
| `--nao-sobrescrever` | sinalização | Impede sobrescrever o arquivo CSV |

Informe `--nivel-inicial-m` ou `--massa-inicial-t`, mas não ambos.
A capacidade em toneladas é calculada pela geometria e pela densidade;
não é uma entrada independente.

## Modelo geométrico

A panela é tratada como um tronco de cone circular com parede interna linear:

- `z`: nível do aço medido a partir do fundo.
- `H`: altura interna da panela.
- `D_inf`: diâmetro interno no fundo.
- `D_sup`: diâmetro interno na boca.
- `e`: offset hidráulico da saída.
- `a = D_inf / 2`: raio inferior.
- `b = (D_sup - D_inf) / (2H)`: inclinação radial.

Para um nível `z`:

- raio interno: `r(z) = a + bz`;
- área horizontal: `A(z) = pi r(z)^2`;
- altura ferrostática: `h(z) = z + e`;
- volume abaixo do nível:
  `V(z) = pi (a^2 z + ab z^2 + b^2 z^3 / 3)`;
- massa restante: `m(z) = rho V(z)`.

## Equações hidráulicas

O modelo considera um jato baseado em Torricelli:

```text
v(z) = Cd * sqrt(2 * g * h(z))
Qv(z) = Cd * area_do_furo * sqrt(2 * g * h(z))
Qm(z) = 60 * rho * Qv(z)
dz/dt = -Qv(z) / A(z)
```

Onde:

- `g = 9,81 m/s²`;
- `rho` está em `t/m³`;
- `Qm` é retornada em `t/min`;
- `d` e `area_do_furo` usam unidades métricas coerentes.

O método analítico utiliza uma solução fechada para geometria e propriedades
constantes. O método numérico usa Heun (RK2) com detecção exata da chegada ao
nível final.

## Saídas

A série exportada contém:

- tempo em segundos;
- nível em metros;
- altura ferrostática;
- volume restante;
- massa restante;
- vazão mássica;
- velocidade do jato.

O resumo consolidado inclui:

- capacidade máxima;
- volume e massa drenados;
- vazão inicial, final e média;
- tempo total;
- comparação entre tempo analítico e numérico;
- razão entre diâmetro do furo e diâmetro inferior;
- quantidade de passos e pontos registrados.

O arquivo CSV pode ser configurado para separado por vírgula ou ponto e vírgula
e pode usar ponto ou vírgula como separador decimal.

## Relação com a planilha original

A equação principal deriva da aba A de `Cópia de Cálculo de vazao.xlsx`.
O projeto usa `Cd = 0,93`, `g = 9,81` e `math.pi` na implementação atual.
A modelagem evita a ambiguidade da planilha original entre densidades em tabelas
distintas, usando um único parâmetro explícito `densidade_t_m3`.

Os valores geométricos padrão não são extraídos da planilha e não representam
dimensões reais da instalação.

## Solver de diâmetro mínimo

O solver está disponível em `simulador_panela_v2.py`, pela função
`resolver_diametro_minimo()` e pela opção `--solver-diametro`.
Também pode ser usado na aba **Solver de Diâmetro** da interface.

Ele calcula dois requisitos:

1. **Enchimento do distribuidor**

   Menor diâmetro necessário para transferir `massa_distribuidor_t` de `z0`
   até `zX` em até `tempo_enchimento_min`.

2. **Vazão mínima no offset ou no fim**

   Menor diâmetro necessário para atingir `vazao_minima_t_min` em:

   - `offset_z0`: `z = 0`, altura hidráulica igual ao offset;
   - `nivel_final`: `z = nivel_final_m`, altura igual ao nível final mais o offset.

O diâmetro teórico ótimo é:

```text
d* = max(d_enchimento, d_vazao_minima)
```

Opcionalmente, o resultado pode ser arredondado para cima em passos comerciais
de 1, 2, 5 ou 10 mm.

Exemplo pela CLI:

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

Exemplo padrão observado pelo projeto:

- diâmetro mínimo de enchimento: `56,210 mm`;
- diâmetro mínimo por vazão: `59,083 mm`;
- diâmetro teórico: `59,083 mm`;
- diâmetro sugerido em múltiplos de 5 mm: `60 mm`;
- restrição dominante: vazão mínima.

## Hipóteses e limites

- a panela é axisimétrica;
- o fundo é considerado plano;
- a superfície do aço é horizontal;
- as paredes internas variam linearmente;
- densidade, Cd e diâmetro efetivo permanecem constantes;
- o refratário não possui perfil irregular;
- não há abertura ou fechamento variável do Slide Gate;
- não há compensação para obstruções;
- não são modelados vórtice, escória, espumas ou fluxo bifásico;
- não é calculado o arraste de escória próximo ao fundo;
- o nível final não representa obrigatoriamente drenagem física completa;
- o offset é um plano hidráulico efetivo e não uma dimensão física inferida automaticamente;
- a aproximação de Torricelli não inclui todas as perdas reais do conjunto.

Com `offset_saida_m = 0` e `nivel_final_m = 0`, a vazão tende a zero no fundo.
A solução analítica foi implementada para tratar esse limite corretamente.

## Validações

O sistema verifica:

- entradas positivas e finitas;
- consistência entre nível e massa inicial;
- nível inicial dentro da altura da panela;
- nível final menor que o nível inicial;
- diâmetro do furo menor que o diâmetro interno do fundo;
- referência válida no solver;
- existência de massa drenável suficiente;
- viabilidade física do diâmetro comercial sugerido;
- coerência entre método analítico e integral numérica.

Também gera alertas para densidade fora da faixa típica, Cd elevado, relação
grande entre furo e fundo, borda livre reduzida, risco de sifonagem ou nível
final próximo ao fundo.

## Interface gráfica

A interface [NiceGUI](https://nicegui.io/) inclui:

- parâmetros da geometria e operação;
- seleção entre nível inicial e massa inicial;
- métodos analítico e numérico;
- corte bidimensional da panela;
- curvas de vazão, nível e massa;
- comparação de cenários;
- tabela temporal;
- cálculo e sensibilidade do diâmetro;
- exportação CSV;
- exportação de gráficos PNG, SVG e PDF;
- modo claro e modo escuro.

## Próximas evoluções recomendadas

1. adicionar testes automatizados para núcleo, validações e solver;
2. comparar o modelo com dados reais da planta;
3. calibrar Cd e o offset por corrida;
4. modelar a abertura variável do Slide Gate;
5. representar throttling e início da restrição;
6. aceitar perfis reais de refratário;
7. incluir formação de vórtice e arraste de escória;
8. padronizar a configuração em arquivo separado;
9. separar funções da interface em módulos menores;
10. manter um registro de versões e resultados validados.

## Origem e segurança de uso

A equação e o coeficiente-base têm origem na aba A da planilha fornecida no
projeto. Os dados padrão são exemplos didáticos.

**O modelo não foi calibrado contra dados reais de planta e não deve ser usado
isoladamente para decisões operacionais de segurança.**
