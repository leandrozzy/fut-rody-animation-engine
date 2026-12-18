# Progresso (atualizado 2026-12-18)

## WP0 Fundação — ✅ executado e verificado
Referências imutáveis (21 arquivos + manifesto SHA-256), cadastro dos 7 personagens, CI de verificação, render de teste no GitHub Actions.

## WP1 Preparação de modelos — ✅ para Rody e Bolinha (executado e verificado no Blender 4.2.9)
`engine/model_prep.py`: importa o pacote Meshy, mede e gera versão derivada (original intacto).
| | Rody | Bolinha |
|--|--|--|
| Triângulos original → derivado | 953.536 → 60.000 | 831.306 → 60.000 |
| Variação de volume | −0,2% | −0,1% |
| Componentes conectados | 1 (malha única fundida) | 1 |
| Normais | volume com sinal positivo (para fora) | idem |
| UV/texturas | sim (2048² → 1024² na prévia GLB) | sim |
| GLB de prévia | 2,3 MB (reimportado e renderizado: OK) | 2,2 MB (OK) |
Escala preservada (altura ≈1,9 unidades em ambos: valor normalizado pelo Meshy, NÃO é altura real — pendente do proprietário).
Cinco modelos restantes (Luna, Robot, Max, Professor Leo, Tico): **não recebidos**.

## WP2 Rig — 🟡 parcial, com limitação comprovada
`engine/rig_auto.py` + `engine/pose_test.py` (rig por anatomia, pesos automáticos + correção geométrica, poses de teste renderizadas).
- **Bolinha (rig de bola, 14 ossos): ✅ nos testes feitos** — braços levantam, esfera íntegra, 0 vértices sem peso. Perna (chute) deforma pouco/ok; falta teste com movimento real.
- **Rody (rig humanoide, 20 ossos): 🟡** pernas, tronco e cabeça deformam bem (chute com joelho dobrado OK). **Braços NÃO são utilizáveis**: as mãos estão fundidas ao calção na malha Meshy (braços para baixo, sem A-pose); qualquer elevação/balanço (até 40°) rasga calção e camisa. Causa: topologia, não pesos.
- **Alternativas** (decisão do proprietário): (a) gerar de novo o Rody no Meshy em A-pose (tentar o site no modo "desktop" do navegador do celular); (b) eu tentar separar braços do tronco por corte de malha automatizado (resultado incerto, custa tempo); (c) usar braços como parte rígida do tronco só em planos distantes (qualidade reduzida).
- Lateralidade: `.L` = lado esquerdo do personagem (+X, personagem olha para −Y). Perna dominante do Rody = esquerda (`thigh.L`/`shin.L`/`foot.L`). Nenhum modelo foi espelhado.
- Expressões faciais (WP3): não iniciadas — as malhas não têm boca/olhos separados; exigirá shape keys ou texturas animadas.

## WP3–WP14: ⬜ não iniciados (ver PLANO.md). O app Android, backend, vozes, roteirista de IA e render de episódio **não existem ainda**; dependem das decisões/credenciais em DECISOES.md.
