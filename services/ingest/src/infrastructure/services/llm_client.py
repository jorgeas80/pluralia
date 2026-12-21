import json
import logging
from typing import Dict, Optional, Tuple

from openai import AsyncOpenAI
from libs.domain.services.analysis_service import NewsAnalyzer

logger = logging.getLogger(__name__)
DEFAULT_SENSATIONALISM_MODEL = "gpt-6-luna"
ANALYSIS_UNAVAILABLE = "Análisis de sensacionalismo no disponible."

SENSATIONALISM_PROMPT = """
Rol: Eres un lingüista experto en análisis político y detección de sesgos.

Objetivo: Calcular el "Índice de Sensacionalismo" (IS) basado en la densidad de adjetivación subjetiva por unidad de información.

Instrucciones:
1. Segmentación de Hechos (Denominador): Identifica "Unidades de Aserción" (hechos verificables, datos, citas directas). Cuenta total = H.
2. Extracción de Adjetivos (Numerador):
   - Tipo A (Funcionales): Descriptivos, técnicos (ej: "pública", "anual"). Valor = 0.
   - Tipo B (Valorativos/Emocionales): Juicios de valor, carga emocional (ej: "preocupante", "brutal", "vergonzoso"). Valor = 1. Cuenta total = A_sub.
3. Cálculo: IS = A_sub / (A_sub + H). (Si A_sub=0 y H=0, IS=0).
4. El resultado es naturalmente entre 0.0 y 1.0. IS > 0.5 indica predominio sensacionalista.

Analiza el siguiente texto (Titular + Descripción):
Titulo: {title}
Descripción: {description}

Formato de Salida (JSON estricto):
{{
  "hechos_count": int,
  "adjetivos_subjetivos": [lista de strings],
  "explicacion_breve": "string justificando",
  "indice_sensacionalismo": float (0.0 - 1.0)
}}
"""

class OpenAINewsAnalyzer(NewsAnalyzer):
    def __init__(self, api_key: str, model: str = DEFAULT_SENSATIONALISM_MODEL):
        self.client = AsyncOpenAI(api_key=api_key)
        self.model = model

    async def analyze_sensationalism(self, title: str, content: str) -> Tuple[Optional[float], str, Dict]:
        try:
            prompt = SENSATIONALISM_PROMPT.format(title=title, description=content)

            response = await self.client.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "system", "content": "You are a helpful assistant that outputs JSON."},
                    {"role": "user", "content": prompt}
                ],
                response_format={"type": "json_object"},
                temperature=0.0,
                **({"reasoning_effort": "none"} if self.model.startswith("gpt-6-luna") else {}),
            )

            content_str = response.choices[0].message.content
            if not content_str:
                raise ValueError("Missing completion content")

            data = json.loads(content_str)

            score = data["indice_sensacionalismo"]
            if type(score) not in (int, float) or not 0 <= score <= 1:
                raise ValueError("Invalid sensationalism score")
            explanation = data["explicacion_breve"]
            if not isinstance(explanation, str) or not explanation.strip():
                raise ValueError("Missing analysis explanation")
            metadata = {
                "hechos_count": data.get("hechos_count"),
                "adjetivos_subjetivos": data.get("adjetivos_subjetivos")
            }

            return float(score), explanation, metadata

        except Exception as e:
            logger.warning("Sensationalism analysis unavailable (model=%s, error=%s)",
                           self.model, type(e).__name__)
            return None, ANALYSIS_UNAVAILABLE, {}
