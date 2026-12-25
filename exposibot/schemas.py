import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from exposibot.security import valid_text


class TextValidatedModel(BaseModel):
    @field_validator("*", mode="before")
    @classmethod
    def validate_text(cls, value):
        if isinstance(value, str) and not valid_text(value):
            raise ValueError("Texto contém caracteres inválidos.")
        return value


# Nomes usados nas primeiras versões. Sem esta equivalência, abrir e editar um sermão
# antigo apagava o propósito já escolhido.
LEGACY_PURPOSES = {
    "Consolação": "Pastoral/Consolador",
    "Ético/Moral": "Ético",
    "Consagração": "Missionário/Consagratório",
}


_POINT_NUMBER = re.compile(r"^\s*\d{1,2}(?:\s*[.)]\s*|\s+[-–—]\s+)(?=[^\W\d_ªº])")


def strip_point_number(title):
    """"1. O amor de Deus" -> "O amor de Deus": quem numera os tópicos é o sermão final."""
    return _POINT_NUMBER.sub("", title)


class SermonPoint(TextValidatedModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    titulo: str = Field(default="", max_length=500)
    texto_base: str = Field(default="", max_length=500)
    explicacao: str = Field(default="", max_length=12000)
    ilustracao: str = Field(default="", max_length=8000)
    aplicacao: str = Field(default="", max_length=8000)
    transicao: str = Field(default="", max_length=2000)


class SermonOutline(TextValidatedModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    ict: str = Field(default="", max_length=2000)
    tese: str = Field(default="", max_length=2000)
    fcd: str = Field(default="", max_length=4000)
    proposito_redentivo: str = Field(default="", max_length=4000)
    proposito_basico: Literal[
        "",
        "Evangelístico",
        "Devocional",
        "Missionário/Consagratório",
        "Pastoral/Consolador",
        "Ético",
        "Doutrinário",
    ] = ""
    proposito_especifico: str = Field(default="", max_length=4000)

    @field_validator("proposito_basico", mode="before")
    @classmethod
    def map_legacy_purpose(cls, value):
        return LEGACY_PURPOSES.get(value, value) if isinstance(value, str) else value

    intro: str = Field(default="", max_length=12000)
    topicos: list[SermonPoint] = Field(default_factory=list, max_length=8)
    conexao_cristocentrica: str = Field(default="", max_length=8000)
    conclusao: str = Field(default="", max_length=12000)
