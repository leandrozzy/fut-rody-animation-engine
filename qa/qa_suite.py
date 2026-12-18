#!/usr/bin/env python3
"""QA em 4 camadas. Só o que é mensurável recebe aprovado/reprovado; o resto fica pendente_revisao_humana.
Uso: python qa/qa_suite.py --video V.mp4 --build-report build_report.json --target 1080x1920@30 --out qa_suite.json"""
import argparse, json, subprocess, sys
ap = argparse.ArgumentParser(); ap.add_argument("--video", required=True); ap.add_argument("--build-report"); ap.add_argument("--target", default="1080x1920@30"); ap.add_argument("--out", required=True)
a = ap.parse_args(); size, fps = a.target.split("@")
pr = json.loads(subprocess.check_output(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", a.video]))
v = next(s for s in pr["streams"] if s["codec_type"] == "video"); n, d = map(int, v["r_frame_rate"].split("/"))
tec = {"codec_h264": v["codec_name"] == "h264", "resolucao_alvo": f'{v["width"]}x{v["height"]}' == size, "fps_alvo": abs(n / d - int(fps)) < .01,
       "audio_aac": any(s["codec_name"] == "aac" for s in pr["streams"] if s["codec_type"] == "audio")}
ani = {}
if a.build_report:
    r = json.load(open(a.build_report))
    ani = {"lateralidade_perna_dominante_por_osso": r.get("kick_foot_is_dominant_leg"), "bola_sem_teletransporte": r.get("ball_teleports_gt_0.9m_per_frame") == 0,
           "bola_sobre_piso": not r.get("ball_below_floor", True),
           "contato_superficie_pe_bola": "NAO_IMPLEMENTADO", "apoio_quadril_equilibrio": "NAO_IMPLEMENTADO", "deformacoes": "NAO_IMPLEMENTADO", "contato_pe_solo": "NAO_IMPLEMENTADO"}
pend = "pendente_revisao_humana"
res = {"tecnico": tec, "animacao": ani,
       "audiovisual": {"enquadramento_visibilidade_personagens": "NAO_IMPLEMENTADO", "sincronizacao_labial": "NAO_IMPLEMENTADO", "mixagem": pend, "pronuncia": pend, "expressoes": pend, "ritmo": pend},
       "artistico": {k: pend for k in ("cenarios", "naturalidade", "consistencia_visual", "emocao", "qualidade_cinematografica", "fidelidade_aos_personagens")}}
falhas = [k for k, x in {**tec, **ani}.items() if x is False]; nao_impl = [k for g in res.values() for k, x in g.items() if x == "NAO_IMPLEMENTADO"]
res["resumo"] = {"tecnico_ok": all(tec.values()), "falhas": falhas, "verificacoes_nao_implementadas": nao_impl, "pronto_para_publicar": False,
                 "motivo": "aprovação artística é exclusiva do proprietário; verificações não implementadas contam como não aprovadas"}
json.dump(res, open(a.out, "w"), ensure_ascii=False, indent=1); print(json.dumps(res["resumo"], ensure_ascii=False)); sys.exit(1 if falhas else 0)
