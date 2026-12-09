class HostValidationMiddleware:
    """
    Validate the Host header against ALLOWED_HOSTS on every request.

    Django only does this lazily when ``request.get_host()`` is called, which
    this service otherwise never does; the explicit check makes sure it only
    answers for the host names it is meant to serve.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.get_host()  # raises DisallowedHost -> HTTP 400
        return self.get_response(request)
