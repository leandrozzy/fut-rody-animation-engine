# Custos e bloqueios consolidados (nada foi contratado)

Valores de planos mudam; **conferir no site do provedor antes de decidir**. Nenhum serviço será contratado sem autorização expressa.

## Autorizações / credenciais realmente indispensáveis
1. **Voz neural pt-BR** (provedor à escolha: ElevenLabs, Google Cloud TTS, Microsoft Azure Speech ou outro). Necessário: escolher o provedor e fornecer a chave (será guardada no backend, nunca no APK). Sem isso só existem as vozes Piper (reprovadas).
2. **LLM para roteiro** (ex.: API Anthropic): chave de API no backend.
3. **Banco/armazenamento/autenticação persistentes**: indicar o projeto Supabase existente (não criar novo) ou autorizar outro.
4. **Render com qualidade final**: CPU do GitHub Actions é gratuito mas lento (≈14 s/quadro a 720p/24 spp). 1080x1920 @ 30 fps com DOF e amostras maiores é inviável em minutos por episódio sem **GPU em nuvem** (custo por hora; a estimar após benchmark). Decisão: autorizar GPU ou aceitar render lento.
5. **Movimentos reais**: Mixamo (gratuito, requer conta Adobe e checar termos de uso comercial), Meshy Motion/DeepMotion (pagos). Alternativa gratuita: bibliotecas CC0 de mocap. Decidir.
6. **Assinatura do APK de release**: autorizar gerar keystore guardada como segredo do GitHub Actions (preciso que você crie o segredo, ou autorize alternativa).
7. **Hospedagem HTTPS direta do APK/MP4**: GitHub Releases (gratuito) serve APK/MP4 por link direto — recomendado, aguardando OK.
8. **Licença comercial dos modelos Meshy** (plano/termos de geração).
9. **Decisões artísticas**: lateralidade (exceto Rody), alturas, personalidades, idades, vozes de cada personagem.

## Pode continuar sem bloqueio
Auditoria/LODs dos modelos, rig IK/FK + faciais/visemas, direção de câmera, biblioteca de cenários com ativos CC0, física por superfície, QA em camadas, backend (código + SQLite/Postgres de teste), app Android (código + build em CI).
