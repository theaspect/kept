"""The setup guide's page (D085): one component (web/components/setup.js) drawing what kept/guide.py says (its state
and choices, which `kept setup` makes too)."""


def page_html() -> str:
    return (
        "<style>body:has(kept-setup) main { max-width:1040px; padding-right:16px; }</style>"
        '<kept-setup></kept-setup><script type="module" src="/static/components/setup.js"></script>'
    )
