import re

import markdown as md
import nh3
from markupsafe import Markup


AUDIT_NOTICE = (
    "Material de estudo assistido por IA — rascunho não validado. A pesquisa pode estar "
    "incompleta ou conter erros, citações imprecisas e interpretações inadequadas. "
    "Consulte as fontes originais e confronte as conclusões com o texto bíblico e a "
    "confessionalidade reformada. A seleção de fontes não atesta cada afirmação; "
    "a revisão editorial, exegética e pastoral e a responsabilidade pelo uso público "
    "são do autor/pregador."
)
# XML 1.0 forbids controls other than tab/newline/CR, surrogates and U+FFFE/U+FFFF.
_INVALID_TEXT = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")


def valid_text(value):
    return isinstance(value, str) and not _INVALID_TEXT.search(value)


def safe_document_text(value):
    return _INVALID_TEXT.sub("\ufffd", "" if value is None else str(value))


ALLOWED_TAGS = {
    "a", "blockquote", "br", "code", "em", "h1", "h2", "h3", "h4",
    "h5", "h6", "hr", "li", "ol", "p", "pre", "strong", "ul",
}
ALLOWED_ATTRIBUTES = {"a": {"href", "title"}}


def render_markdown(text):
    """Renderiza Markdown e sanitiza o HTML final com uma allowlist explícita."""
    # Pesquisas já salvas trazem "\\|" nos títulos das fontes; a barra não deve aparecer.
    source = safe_document_text(text).replace("\\|", "|")
    rendered = md.markdown(source, extensions=["sane_lists"])
    cleaned = nh3.clean(
        rendered,
        tags=ALLOWED_TAGS,
        attributes=ALLOWED_ATTRIBUTES,
        link_rel="noopener noreferrer nofollow",
        url_schemes={"https", "http"},
    )
    return Markup(cleaned)
