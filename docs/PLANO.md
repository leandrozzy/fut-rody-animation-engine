# Plano de implementação (pacotes de trabalho)

Legenda: ✅ feito e verificado · 🟡 parcial · ⬜ não iniciado · ⛔ bloqueado (ver DECISOES.md)

| WP | Pacote | Depende de | Estado |
|----|--------|-----------|--------|
| 0 | Fundação: referências imutáveis, cadastro, Blender headless, CI | — | ✅ |
| 1 | Preparação de modelos: análise, normalização, decimação, export GLB, relatório | WP0 | ✅ Rody, Bolinha (outros 5 modelos não recebidos) |
| 2 | Rig por anatomia (humanoide / bola / robô) + skinning + pose de descanso | WP1 | 🟡 Bolinha ok; Rody sem braços utilizáveis |
| 3 | Expressões faciais (shape keys/ossos) | WP2 | ⬜ |
| 4 | Biblioteca de movimentos (ciclos + futebol), retargeting, anti-deslize | WP2 | ⬜ |
| 5 | Motor de futebol (física da bola, contato por osso/pé, gol) | WP4 | ⬜ |
| 6 | Esquema JSON do plano de cena + validador + verificação de recursos | WP0 | ⬜ |
| 7 | Cenários 3D utilizáveis (campo, quadra, estádio…) | WP0 | ⬜ |
| 8 | Direção cinematográfica automática (câmeras/luz) | WP6,7 | ⬜ |
| 9 | Áudio: voz (provedor a autorizar), lip-sync, música, mixagem | WP6 | ⛔ provedor/credencial |
| 10 | Pipeline de episódio: segmentos, composição FFmpeg, QA, histórico | WP5,8,9 | ⬜ |
| 11 | Backend API + fila persistente + armazenamento (reusar Supabase existente) | WP10 | ⛔ credenciais/projeto |
| 12 | IA de roteiro (enredo → plano) | WP6,11 | ⛔ provedor de LLM a autorizar |
| 13 | App Android (Kotlin/Compose): cadastro, visualizador GLB, fluxo, aprovação, player, download; APK por CI | WP1,11 | ⬜ |
| 14 | Continuidade da série (temporadas, memória) | WP11 | ⬜ |

Regras: cada pacote termina com teste executado e resultado registrado em PROGRESSO.md; nada é marcado ✅ sem verificação.
Custos: render em GitHub Actions (CPU, cota gratuita) é o único processamento garantido sem custo; GPU/nuvem/vozes pagas exigem autorização.

## Replanejamento pós-Auditoria 001 (nada abaixo está feito)
| WP | Pacote | Depende de |
|---|---|---|
| A1 | LODs e auditoria visual por modelo (materiais, Bolinha dourado, rosto, mãos) + comparação com referências | — |
| A2 | Rig IK/FK, controles, olhos, boca, shape keys/visemas | A1 |
| A3 | Biblioteca de movimentos reais + retargeting + contato de pés (futebol primeiro) | A2, decisão de fonte |
| A4 | Física da bola por superfície + reação do corpo | A3 |
| A5 | Biblioteca de cenários com ativos PBR CC0/originais | — |
| A6 | Direção de câmera 9:16 + validação de visibilidade | A5 |
| A7 | Voz neural configurável (adaptadores) + lip-sync por visemas | credencial de voz |
| A8 | QA em 4 camadas | contínuo |
| A9 | Backend (API, auth, fila persistente, cancelar/retomar, cache, render por cena) | credenciais |
| A10 | IA de roteiro + aprovação + memória narrativa | chave LLM |
| A11 | APK completo (17 telas) + release assinado + links HTTPS | A9 |
| A12 | Novo piloto 30 s + demonstração dos 7 | A1–A8 |
