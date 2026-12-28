"""Preferência bilíngue comum às respostas geradas."""
import re

def requests_json(text):
    return bool(re.search(r'\b(?:retorne|responda|return|respond|output)\b[^\n.]{0,100}\bJSON\b', text, re.I))


def source_language_instruction(original_request):
    from ..media.speech_language import resolve
    declarations = [(match.start(), language) for pattern, language in (
        (r'\b(?:em\s+ingl[eê]s|in\s+english|speak\s+english)\b', 'en-US'),
        (r'\b(?:em\s+portugu[eê]s|in\s+(?:brazilian\s+)?portuguese)\b', 'pt-BR'))
        for match in re.finditer(pattern, original_request, re.I)]
    language = max(declarations)[1] if declarations else resolve(original_request)
    if language == 'en-US':
        return ' Answer the original request in English. The language of retrieved sources does not change the requested response language.'
    return ' Responda ao pedido original em português brasileiro. O idioma das fontes não muda o idioma solicitado.'

RESPONSE_LANGUAGE = (
    "Use português brasileiro natural como padrão. Se o usuário falar ou pedir resposta em inglês, "
    "responda em inglês natural. Siga a preferência de idioma mais recente do usuário. "
    "Não traduza nomes de comandos, código ou identificadores técnicos. "
    "Respeite o formato solicitado. Quando for pedido apenas JSON, não acrescente explicações nem cercas Markdown. "
    "Em exercícios com dados fornecidos, raciocine sobre esses dados sem inventar fatos adicionais. "
)
