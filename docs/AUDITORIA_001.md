# Auditoria 001 — reprovação do piloto ep001 (2026-12-18)

O proprietário **reprovou integralmente** `episodes/ep001_piloto/output/ep001_piloto.mp4` e **não aprovou** nenhum modelo. Nada é artisticamente aprovado sem autorização dele. O QA anterior (FFprobe, luminância, áudio presente) só provava integridade técnica; **não** provava qualidade — o relatório "aprovado" daquele QA foi uma conclusão indevida e fica revogado.

## Diagnóstico (o que existe × o que o padrão exige)
| Área | Estado atual (verificado no código/vídeo) | Veredito | Substituição |
|---|---|---|---|
| Modelos | 7 FBX Meshy decimados a 80 k tris; materiais/textura não comparados com as referências; Bolinha sem acabamento dourado verificado | Insuficiente | LODs separados (Android / produção / final) sem decimação indiscriminada; auditoria por modelo; comparação render × referência |
| Rig | esqueleto simples + pesos automáticos, só FK | Insuficiente | IK/FK, controles de mãos/pés/olhos, rosto/boca, shape keys, retargeting |
| Animação | senos/rotações FK procedurais | Reprovado | biblioteca de movimentos reais retargetados (futebol primeiro); licença a confirmar |
| Rosto/lábios | nenhum; só pulso de cabeça/corpo | Reprovado | visemas/shape keys, piscadas, olhos, emoções |
| Voz | Piper masculina adulta com pitch | Reprovado | provedor neural configurável (ver `docs/CUSTOS_E_BLOQUEIOS.md`) |
| Cenário | plano, cubos, esferas | Reprovado | biblioteca de ambientes com ativos PBR licenciados/originais |
| Câmera | longe, céu dominante, costas | Reprovado | direção por finalidade narrativa, 9:16, validação de visibilidade |
| Luz/render | lavado | Reprovado | direção de arte, DOF, 1080x1920 @ 30 fps |
| Física | validada só por distância osso–centro da bola | Insuficiente | contato por superfície do pé, apoio, quadril, reação |
| QA | integridade técnica apenas | Insuficiente | 4 camadas; artístico = pendente de revisão humana |
| Roteiro | fixo em `plan.json`, sem IA | Não atende | IA configurável + aprovação do enredo |
| App/backend | **inexistentes** | Não feito | WP11/WP13 |

## Preservado (útil)
Referências/FBX imutáveis e verificação SHA-256; cadastro e guardas de lateralidade/espelhamento; extração/diagnóstico dos modelos; auto-rig como base de pesos; simulação da bola (base, a revalidar por superfície); estrutura de shards em CI + composição FFmpeg; biblioteca de vozes só como protótipo.

## Regras novas (valem para todo o projeto)
1. Nenhum resultado é "aprovado" artisticamente por ferramenta; fica `pendente_revisao_humana`.
2. Limites de QA não podem ser afrouxados só para passar.
3. Vozes provisórias nunca são apresentadas como qualidade profissional.
4. Padrão final: 1080x1920, 30 fps, H.264/AAC, 9:16. Resolução ≠ qualidade.
5. Não esconder defeito de malha com câmera distante.
