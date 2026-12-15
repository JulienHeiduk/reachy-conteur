"""LLM optionnel (API compatible OpenAI : Ollama, LM Studio, vLLM, OpenAI…).

Deux usages :
1. `route()` : comprendre une demande que l'analyseur déterministe n'a pas reconnue ;
2. `answer()` : répondre à une question des joueurs **uniquement** à partir des passages
   déjà lus pendant la partie (pas de spoiler).
"""

from __future__ import annotations

import json
import logging
import os
import re
import urllib.request

log = logging.getLogger(__name__)


class LLM:
    def __init__(self, cfg: dict) -> None:
        c = cfg.get("llm", {})
        self.base_url = c.get("base_url", "http://localhost:11434/v1").rstrip("/")
        self.model = c.get("model", "qwen3:8b")
        self.api_key = os.environ.get(c.get("api_key_env", "OPENAI_API_KEY"), "ollama")
        self.timeout = float(c.get("timeout", 30))

    def _chat(self, system: str, user: str, json_mode: bool = False) -> str:
        body = {"model": self.model, "temperature": 0.2,
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        req = urllib.request.Request(f"{self.base_url}/chat/completions", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json",
                                              "Authorization": f"Bearer {self.api_key}"})
        with urllib.request.urlopen(req, timeout=self.timeout) as r:
            out = json.loads(r.read())
        text = out["choices"][0]["message"]["content"]
        return re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()  # modèles « raisonneurs »

    def route(self, utterance: str, context: dict) -> dict:
        system = (
            "Tu aides un robot conteur à comprendre les joueurs d'un jeu de plateau. "
            "Réponds UNIQUEMENT par un objet JSON avec les clés 'intent' et 'target'. "
            "intent ∈ [location, section, event, encounter, victory, dice, list, where, repeat, help, question, unknown]. "
            "target : l'identifiant exact choisi dans les listes fournies (ou un nombre pour event/encounter/dice)."
        )
        user = json.dumps({"phrase_du_joueur": utterance, **context}, ensure_ascii=False)
        try:
            return json.loads(self._chat(system, user, json_mode=True))
        except Exception as exc:
            log.warning("LLM indisponible pour l'aiguillage : %s", exc)
            return {"intent": "unknown"}

    def answer(self, question: str, transcript: str) -> str | None:
        system = (
            "Tu es le conteur d'une aventure de jeu de rôle. Réponds en français, en 2 phrases maximum, "
            "sur un ton de conteur. Utilise SEULEMENT les passages déjà lus ci-dessous ; si la réponse n'y est "
            "pas, dis avec malice que l'histoire ne l'a pas encore révélé. Ne révèle jamais la suite."
        )
        user = f"Passages déjà lus :\n{transcript[-12000:]}\n\nQuestion des joueurs : {question}"
        try:
            return self._chat(system, user)
        except Exception as exc:
            log.warning("LLM indisponible pour la question : %s", exc)
            return None
