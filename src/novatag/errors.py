class novatagError(Exception):
    pass


class novatagStoreConnectionError(novatagError):
    def __init__(self, error_message: str) -> None:
        super().__init__(
            f"Connection to Apple Music/iTunes Store failed due to error: ${error_message}"
        )


class novatagNoTagsPresentError(novatagError):
    def __init__(self) -> None:
        super().__init__("No tags present")


class novatagUnsupportedTypeError(novatagError):
    def __init__(self, unsupported_type: str) -> None:
        super().__init__(f"Unsupported type: {unsupported_type}")


class novatagMusicBrainzConnectionError(novatagError):
    def __init__(self, error_message: str) -> None:
        super().__init__(f"Connection to MusicBrainz failed: {error_message}")
