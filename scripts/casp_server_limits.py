"""CASP-only server request extension; ordinary Mem0 requests retain old limits."""


def generation_limit(request):
    value = request.get('casp_max_new_tokens', 10000)
    if type(value) is not int or not 1 <= value <= 10000:
        raise ValueError('casp_max_new_tokens must be an integer between 1 and 10000')
    return value
