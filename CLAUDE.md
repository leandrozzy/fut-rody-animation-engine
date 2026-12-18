# CLAUDE.md — Fut Rody (motor de produção de série 3D infantil)

Regras permanentes. Valem para toda sessão, sem exceção, salvo mudança explícita do responsável pelo projeto.

## Contexto
- Série infantil de animação 3D profissional **Fut Rody**. Este repositório é o **motor de produção** (pipeline), não um aplicativo.
- O responsável usa **somente um celular Android**. Toda programação, configuração, processamento, automação e teste é feito por Claude em ambiente remoto Linux / GitHub Actions. Nada deve exigir PC, instalação local ou interface gráfica do usuário.
- Idioma da conversa e dos documentos: **português do Brasil**. Identificadores de código em inglês.

## Etapas e aprovação
- Trabalhar por etapas/pacotes. A partir de 2026-12-18 o proprietário autorizou seguir sem aprovação a cada etapa (ver abaixo); decisões artísticas e aprovações de fidelidade continuam exigindo o proprietário.
- **Etapa 1 (concluída):** referências imutáveis, cadastro, estrutura, Blender headless, workflow de teste.
- **Autorizado expressamente em 2026-12-18:** desenvolver o aplicativo Android **FUT RODY AI STUDIO**, backend, workers e produção de vídeo (especificação em `docs/ESPECIFICACAO_STUDIO.md`). Execução em **pacotes de trabalho** ordenados por dependência, com testes internos; só interromper o proprietário para autorização, credencial, contratação ou decisão artística indispensável. Planejamento/progresso/decisões ficam em `docs/PLANO.md`, `docs/PROGRESSO.md`, `docs/DECISOES.md`, para continuar em novas sessões.
- **Serviços pagos ou com credencial** (ElevenLabs, nuvem GPU, armazenamento, Supabase etc.): só com autorização expressa; reaproveitar projetos Supabase existentes do proprietário, nunca criar novo sem pedir.
- Não criar Pull Request sem pedido explícito. Desenvolver na branch designada para a sessão.

## Personagens (elenco canônico)
Rody, Bolinha, Luna, Robot, Max, Professor Leo e Tico (goleiro). Usar exatamente esses nomes. Cadastro em `characters/characters.json`.
- **Rody é obrigatoriamente CANHOTO: perna dominante ESQUERDA** (e mão esquerda) em rig, animação, cena e QA.
- **Lateralidade de futebol** (perna) é por personagem: `left` (canhoto), `right` (destro) ou `ambidextrous`; **distinta da lateralidade da mão** (`dominant_hand`). Validar por ossos/pés/contato real com a bola, nunca pela posição na tela.
- **Todo personagem precisa ter perna dominante definida.** Só o Rody está definido; os demais ficam `pending_user_definition` e **não podem ser rigados/animados** até o responsável decidir. Nunca presumir. Use `engine/guards.py::require_dominant_leg`.
- **Proibido espelhar** (escala negativa, flip de rig/animação/render) qualquer personagem: tornaria Rody destro e inverteria logotipos. Use `engine/guards.py`.
- **Nenhuma aparência, uniforme ou proporção pode ser alterada sem autorização explícita** do responsável, registrada antes em `governance/AUTHORIZATIONS.md`. Isso inclui cores, penteado, logotipo, acessórios, escala e proporções entre personagens.
- Não inventar detalhes de personagem não visíveis nas referências. Se faltar informação, registrar como pendente e perguntar.
- A régua que aparece em referências do Max (original e prancha) **não é medida confiável**; altura/proporções só por decisão do responsável.

## Referências originais imutáveis
- `references/originals/**` e `references/MANIFEST.json` **nunca** são editados, sobrescritos, recomprimidos, renomeados ou apagados. Estão com permissão de somente leitura e protegidos por SHA-256.
- Antes de qualquer trabalho de produção, e em CI, rodar `python3 -I tools/refs.py verify`. Divergência = parar e avisar.
- Trabalho derivado (recortes, model sheets, texturas) vai para pastas próprias, nunca sobre os originais. Novas referências entram como **novos arquivos** (`tools/refs.py add`, que só acrescenta ao manifesto) e novo registro, com aprovação. Cópias limpas/editadas ficam em `derived/`.

## Modelos 3D recebidos
- `models_source/**` (e `models_source/MANIFEST.json`) são **originais imutáveis** entregues pelo responsável, guardados com Git LFS e verificados por SHA-256 (`tools/refs.py verify`). Nunca editar nem renomear; trabalho derivado vai para `models/`.
- Os arquivos `.fbx` de lá são pacotes **ZIP do Meshy AI** (fbx + texturas). Modelos de IA recebidos são **material bruto**: malha única de ~1 milhão de polígonos, sem rig, e **não aprovados** em fidelidade. Não usar em episódio sem retopologia/rig e aprovação do responsável.
- Confirmar a licença/plano de geração antes de uso comercial; nunca contratar serviço pago.

## Honestidade e resultados
- **Não inventar resultados.** Só afirmar que algo funciona se foi executado e verificado; mostrar falhas como falhas, com a saída real.
- Distinguir sempre: *executado e verificado* / *escrito mas não executado* / *não feito*.
- Renders de teste que usam cartões planos das referências **não são modelos de personagem** e não podem ser apresentados como tais.

## Custos e ferramentas
- **Nenhum serviço pago.** Apenas software livre/gratuito: Blender, Python, FFmpeg, GitHub Actions (cota gratuita), ferramentas open-source de voz.
- Blender com **versão fixa** (4.2.9 LTS) instalado por `tools/setup_blender.sh` com SHA-256 verificado. Render em CI: **Cycles CPU**, headless (`blender -b -noaudio`), sem dependência de GPU/tela.
- Respeitar licenças; não usar material protegido de terceiros nem clonar voz de pessoas reais.

## Estrutura
`references/` originais + manifesto · `derived/` cópias derivadas das referências · `characters/` cadastro · `models/` 3D · `animation/` movimentos · `voices/` · `sets/` cenários · `scripts/` roteiros · `engine/` código Blender/Python · `render/` perfis · `qa/` controle de qualidade · `episodes/` histórico · `governance/` autorizações · `tools/` utilitários · `docs/`.

## Qualidade e segurança
- Todo render passa por QA automatizado (`qa/`) e o resultado fica registrado; falhou, não publica como "pronto".
- Saídas pesadas (renders, vídeos) vão como artefatos de CI ou fora do git; não versionar binários grandes sem necessidade.
- Dados pessoais do responsável não entram em arquivos, commits, nomes de artefatos ou serviços externos.
- Código de teste/CI com `permissions` mínimas; sem segredos no repositório.

## Auditoria 001 (2026-12-18) — padrão de qualidade e aprovação
- O piloto `ep001_piloto.mp4` foi **REPROVADO** pelo proprietário; modelos **não aprovados**. Ver `docs/AUDITORIA_001.md`. Nunca apresentar como qualidade final.
- **Aprovação artística é exclusiva do proprietário.** QA automático cobre técnico/animação/audiovisual mensurável; o artístico fica `pendente_revisao_humana`. Proibido afrouxar limites só para passar.
- Padrão final de vídeo: **1080x1920, 30 fps, MP4 H.264, AAC, 9:16**. Resolução isolada não é qualidade.
- Proibido: decimação indiscriminada (manter LODs: Android / produção / render final), esconder defeitos com câmera distante, cenário só de primitivas, vozes com pitch como finais, lip-sync por pulso de cabeça/corpo, animação final só por senos/FK.
- Lateralidade: validar por contato real pé–bola, perna de apoio, quadril e reação; pendente nunca é registrada como definitiva.
- Custos/contratações: ver `docs/CUSTOS_E_BLOQUEIOS.md`; nada contratado sem autorização.
