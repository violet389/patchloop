# ruff: noqa: UP032
# Keep this legacy formatter as a migration fixture.
def render(number, tag):
    return '<span data-tag="{}">{}</span>'.format(tag, number)
