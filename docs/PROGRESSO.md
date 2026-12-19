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

## 2026-12-18 — Piloto ep001 (15 s) produzido pelo pipeline

**Executado e verificado** (GitHub Actions, run 50288079202, sucesso):
- Cena procedural (campo, gol com rede, céu, árvores) + Rody (perna esquerda) e Bolinha (perna direita **provisória**) com rigs v2; animação FK (corrida, chute, comemoração); bola com física (gravidade, quique, rolagem, rede) e posição do pé no chute.
- Validação automática da bola/chutes: velocidade máx. 7,3 m/s, 0 saltos, nunca abaixo do piso, chutes com a perna dominante, contato ≤ 0,22 m, gol no quadro 194 (8,04 s).
- Áudio: falas (Piper pt-BR, vozes **provisórias**), trilha instrumental original procedural (124 BPM), efeitos de chute/rede/torcida; mixagem com ducking.
- Render Cycles CPU, 12 shards × 30 quadros, 720x1280 @ 24 fps, 24 amostras (+denoise); vídeo H.264/AAC 15 s, 4,5 MB.
- QA de vídeo automática aprovada (`episodes/ep001_piloto/output/qa_video.json`).
- Primeira execução reprovada no QA (imagem superexposta) → corrigida (céu/exposição) e re-renderizada.

**Limitações reais:** lábios não articulam (malha Meshy sem boca separada: só pulsos de cabeça/corpo); movimentos FK procedurais simples; cenário low-poly estilizado; alturas e pernas de Bolinha são provisórias; vozes sintéticas derivadas de vozes masculinas adultas (pitch). Nenhum modelo aprovado pelo proprietário.

**Não feito ainda:** backend (fila persistente/cancelar/recuperar/cache), APK Android, player no app, link de instalação, geração de roteiro por IA (requer credencial), memória narrativa.

## 2026-12-18 — REVOGAÇÃO
O piloto de 15 s e seu 'QA aprovado' acima **foram reprovados pelo proprietário**; o texto anterior descreve apenas o que foi executado tecnicamente, não qualidade. Aprovação artística: nenhuma. Ver `docs/AUDITORIA_001.md`, `docs/CUSTOS_E_BLOQUEIOS.md`. Backend/APK continuam **não feitos**.

## 2026-12-18 — Backend e APK de desenvolvimento
**Executado e verificado:** `backend/` (API REST, auth PBKDF2+token, SQLite, fila persistente com worker, progresso por cena, cancelar/retomar, cache por hash de cena, correção por texto reprocessando só cenas alteradas, memória narrativa, travas: Rody canhoto, lateralidade pendente e voz obrigatórias antes de produzir; provedores LLM/ElevenLabs/Piper só no servidor). 3 testes de integração passam (local e no Actions) — o LLM nesses testes é um **dublê local**, e o executor 'test' gera clipes cinza: prova fila/API/cache, **não** roteiro por IA nem render Blender.
APK debug compila no Actions (`android/`, run 50404487314), 14,8 MB, instalável (assinatura de debug). **Não foi testado em aparelho/emulador.** Telas implementadas: login/servidor, início, personagens (altura, idade, personalidade, lateralidade, visualizador 3D via model-viewer, ouvir/escolher voz), criar episódio (ideia, min/s, 1–7 personagens, extras, cenários por regras, enredo IA, aprovar/regenerar, produzir, progresso, cancelar), biblioteca/player, correção por texto, compartilhar, config de provedores.
**Pendente/limitações:** executor Blender por cena (`engine/scene_render.py` não existe → produção real fica `blocked`); sem hospedagem permanente do backend (o app precisa de URL); sem LLM/voz neural configurados; cenários são catálogo sem modelos 3D; telas Storyboard/Temporadas/Movimentos/Custos ainda não existem; sem assinatura release. Release do GitHub não é permitido a esta sessão, então o APK está em `dist/`.

## 2026-12-19 — Motor de cena conectado ao backend
**Executado e verificado:** `engine/scene_render.py` (beats → coreografia/câmera/áudio → validação física/lateralidade → Blender Cycles → MP4) chamado pelo executor `blender` do backend; backend com admin, tokens com expiração/revogação, URLs assinadas (vídeo/modelo/voz), limites de requisição e de consumo de APIs pagas, validação de roteiro, cache versionado (modelo/motor/movimento/voz/cenário), isolamento por usuário, cancelamento durante o render, recuperação após reinício, snapshot de voz por episódio (10 testes automatizados; LLM e render são dublês nesses testes). Piloto de 30 s v1 renderizado no Actions pelo motor (723x1286, 30 fps, 32 spp, 30 shards): `episodes/ep002_piloto/output_v1/`. Contato pé–bola agora medido pela superfície da bola ao osso do pé (antes era uma métrica circular): folgas 0,11–0,15 m — **não é toque pleno**.
**Limitações reais:** movimento FK procedural; rosto/boca sem articulação (sem lip-sync real); vozes Piper provisórias; cenário = campo procedural (catálogo de cenários sem 3D; `scenario_applied=false`); extras sem modelo 3D (cenas com extras são recusadas); resolução 1080x1920 inviável sem GPU; teste integrado backend→Blender completo (9 s) ainda em ajuste (a 1ª tentativa estourou 1 h por render lento em 4 vCPU); Docker escrito mas não construído; app não testado em aparelho/emulador; demonstração dos 7 personagens **não produzida**; notificações push exigem Firebase.
