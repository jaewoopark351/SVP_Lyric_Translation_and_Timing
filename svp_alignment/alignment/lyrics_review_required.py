"""Signal that the supplied lyrics need to be checked against the performance."""


class LyricsReviewRequired(ValueError):
    """The vocal transcription cannot establish which source lines were sung."""
