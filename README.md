# Fut Rody — motor de produção de animação 3D

Pipeline automatizado (Blender + Python, Linux headless) da série infantil **Fut Rody**.
Regras permanentes: [`CLAUDE.md`](CLAUDE.md). Plano e estado: [`docs/ETAPAS.md`](docs/ETAPAS.md).

Comandos úteis (Linux):
```
python3 -I tools/refs.py verify                 # integridade das referências + cadastro
tools/setup_blender.sh                          # instala Blender 4.2.9 (SHA-256 verificado)
blender -b -noaudio --python engine/render_test.py -- --out out
python3 -I qa/check_render.py out               # QA do render (requer Pillow)
```
Teste no GitHub: aba **Actions → "Teste de renderização (manual)" → Run workflow**; o resultado sai como artefato `fut-rody-render-test`.
