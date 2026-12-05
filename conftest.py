from hypothesis import settings

settings.register_profile("ripple", derandomize=True, deadline=None, print_blob=True)
settings.load_profile("ripple")
