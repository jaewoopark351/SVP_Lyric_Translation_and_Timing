"""Request measured Korean syllable units from an existing forced aligner."""

from .transcript import clean_qwen_token, qwen_alignment_text


class KoreanSyllableAligner:
    """Adapt timestamp input without owning model resources or changing output."""

    def __init__(self, aligner):
        self._aligner = aligner

    def align(self, audio, text, language):
        texts = text if isinstance(text, list) else [text]
        languages = language if isinstance(language, list) else [language]
        if len(languages) == 1:
            languages = languages * len(texts)
        # Preserve the SDK's batch validation and non-Korean input contract.
        if len(languages) != len(texts) or 'Korean' not in languages:
            return self._aligner.align(audio=audio, text=text, language=language)
        prepared = []
        for source, language_name in zip(texts, languages):
            if language_name == 'Korean':
                words = [{'normalized': clean_qwen_token(token)} for token in source.split()]
                source = qwen_alignment_text(words, language_name)
            prepared.append(source)
        return self._aligner.align(audio=audio, text=prepared if isinstance(text, list) else prepared[0],
                                   language=language)
