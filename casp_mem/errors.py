class GuardViolation(ValueError):
    """An explicit pre-write safety decision, not an infrastructure error."""


class JSONRetriesExhausted(RuntimeError):
    """A structured response remained invalid after the configured retries."""


class IncompleteModelResponse(ValueError):
    """A model response did not finish normally, with non-sensitive metadata."""
    def __init__(self, *, finish_reason=None, choices_empty=False, input_tokens=None,
                 output_tokens=None, max_tokens=None):
        super().__init__('model response truncated or incomplete')
        self.finish_reason = finish_reason
        self.choices_empty = choices_empty
        self.input_tokens = input_tokens
        self.output_tokens = output_tokens
        self.max_tokens = max_tokens

    def __str__(self):
        return (f'{super().__str__()} (finish_reason={self.finish_reason!r}, '
                f'choices_empty={self.choices_empty!r}, input_tokens={self.input_tokens!r}, '
                f'output_tokens={self.output_tokens!r}, max_tokens={self.max_tokens!r})')
