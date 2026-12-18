"""Interfaces de integração (IA de roteiro e voz). Credenciais ficam SOMENTE no servidor (tabela settings / variáveis de ambiente).
Sem credencial: levanta ProviderNotConfigured — nunca devolve roteiro/voz fingindo ser IA."""
import base64, json, os, subprocess, sys, urllib.request
class ProviderNotConfigured(Exception): pass

def _post(url, headers, body, timeout=120):
    req = urllib.request.Request(url, json.dumps(body).encode(), {"content-type": "application/json", **headers})
    with urllib.request.urlopen(req, timeout=timeout) as r: return r.read(), r.headers

class LLM:
    def __init__(self, cfg): self.cfg = cfg or {}
    def complete(self, system, prompt, max_tokens=4000):
        p = self.cfg.get("provider") or os.environ.get("FUTRODY_LLM_PROVIDER")
        key = self.cfg.get("api_key") or os.environ.get("FUTRODY_LLM_KEY")
        model = self.cfg.get("model") or os.environ.get("FUTRODY_LLM_MODEL")
        if not (p and key and model): raise ProviderNotConfigured("llm: configure provider, api_key e model em /api/settings/providers")
        if p == "anthropic":
            b, _ = _post("https://api.anthropic.com/v1/messages", {"x-api-key": key, "anthropic-version": "2023-06-01"},
                         {"model": model, "max_tokens": max_tokens, "system": system, "messages": [{"role": "user", "content": prompt}]})
            return "".join(c.get("text", "") for c in json.loads(b)["content"])
        if p == "openai_compatible":
            base = self.cfg.get("base_url") or os.environ.get("FUTRODY_LLM_BASE", "https://api.openai.com/v1")
            b, _ = _post(base.rstrip("/") + "/chat/completions", {"authorization": "Bearer " + key},
                         {"model": model, "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}], "max_tokens": max_tokens})
            return json.loads(b)["choices"][0]["message"]["content"]
        raise ProviderNotConfigured(f"llm: provedor desconhecido {p}")

class Voice:
    def __init__(self, cfg): self.cfg = cfg or {}
    def catalog(self):
        """Vozes disponíveis. Piper = provisória (reprovada como padrão profissional)."""
        out = []
        lib = json.load(open(os.path.join(os.path.dirname(__file__), "..", "voices", "voices.json"), encoding="utf-8"))
        for v in lib["voices"]: out.append({"id": "piper:" + v["id"], "provider": "piper", "label": v.get("label", v["id"]), "tier": "provisoria", "sample": v["id"]})
        if self.cfg.get("elevenlabs_key"):
            try:
                req = urllib.request.Request("https://api.elevenlabs.io/v1/voices", headers={"xi-api-key": self.cfg["elevenlabs_key"]})
                for v in json.load(urllib.request.urlopen(req, timeout=30))["voices"]:
                    out.append({"id": "elevenlabs:" + v["voice_id"], "provider": "elevenlabs", "label": v["name"], "tier": "neural", "labels": v.get("labels", {}), "preview_url": v.get("preview_url")})
            except Exception as e: out.append({"id": "elevenlabs:_erro", "provider": "elevenlabs", "label": f"erro ao listar: {e}", "tier": "erro"})
        return out
    def synth(self, voice_id, text, out_path):
        prov, vid = voice_id.split(":", 1)
        if prov == "elevenlabs":
            key = self.cfg.get("elevenlabs_key") or os.environ.get("ELEVENLABS_API_KEY")
            if not key: raise ProviderNotConfigured("elevenlabs: chave ausente")
            b, _ = _post(f"https://api.elevenlabs.io/v1/text-to-speech/{vid}", {"xi-api-key": key, "accept": "audio/mpeg"}, {"text": text, "model_id": "eleven_multilingual_v2"})
            open(out_path, "wb").write(b); return out_path
        if prov == "piper":
            models = self.cfg.get("piper_models") or os.environ.get("FUTRODY_PIPER_MODELS")
            if not models: raise ProviderNotConfigured("piper: defina piper_models")
            subprocess.run([self.cfg.get("python") or os.environ.get("FUTRODY_PYTHON") or sys.executable, os.path.join(os.path.dirname(__file__), "..", "engine", "tts.py"), "--voice", vid, "--text", text, "--out", out_path, "--models", models], check=True)
            return out_path
        raise ProviderNotConfigured(f"voz: provedor {prov} sem adaptador")
