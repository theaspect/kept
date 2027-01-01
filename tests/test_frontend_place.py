"""The address holds the place (60-FRONTEND, the user: "record it for all scrollable pages as guidance"): a page that
reads its content after it loads and draws it as a list writes the row being read into its address, or says here
why it need not. The People page had been left out (the user, 2027-01-01: "опять скролл не сохраняет урл", "почему
пропускаешь рекомендации"): a new page is now caught here."""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "src" / "kept"

# A component that reads data and draws a list, but keeps no place of its own: why not
EXEMPT = {
    "activity.js": "the faint loading line at the bottom of every page",
    "block-edit.js": "block editing on a chat's page, whose message list keeps the place",
    "chat-list.js": "a part of the settings page, which keeps the place",
    "chat-settings.js": "a chat's settings dialog",
    "data-folder.js": "a part of the settings page, which keeps the place",
    "import.js": "a form of a few steps; its export's contents are shown folded",
    "menu.js": "the top bar's menu",
    "message-parts.js": "a card's parts, inside a message list",
    "message.js": "a message's card, inside a message list",
    "rail.js": "the date rail beside a message list, which keeps the place",
    "search.js": "the Search page's heading; its results are a message list, which keeps the place",
    "secret-store.js": "a short list of the store's names and ways in",
    "setup.js": "the setup guide: the step being done is its place",
    "status-bar.js": "the status line of every page",
    "stop.js": "a part of the settings page, which keeps the place",
}
KEEPS = re.compile(r"followRows|openAt")  # address.js; a page writing its own address for another reason does not count
# Those keeping the place their own way, checked by hand: where
OWN_WAY = {
    "compare.js": "its open folders and the line at the top, as ?at= (its own followLines)",
    "message-list.js": "a chat's messages: ?before= and the message being read, as #m<id>",
    "settings.js": "the setting at the top, as #s-<name> (its own onScroll)",
}


def components() -> list[Path]:
    return sorted([*ROOT.glob("viewer/web/components/*.js"), *ROOT.glob("*/*/web/*.js")])


class PlaceInTheAddressTest(unittest.TestCase):
    def test_every_page_drawing_a_list_keeps_its_place_or_says_why_not(self):
        left_out = []
        for path in components():
            text = path.read_text(encoding="utf-8")
            draws_a_list = re.search(r"getJSON|fetch\(", text) and ".map(" in text
            if draws_a_list and not KEEPS.search(text) and path.name not in {**EXEMPT, **OWN_WAY}:
                left_out.append(path.relative_to(ROOT).as_posix())
        self.assertEqual(
            left_out, [], "write the place into the address (address.js followRows, openAt) or say why not"
        )

    def test_the_exemptions_are_of_files_that_are_there(self):
        names = {p.name for p in components()}
        self.assertEqual(sorted(set(EXEMPT) - names), [])
        self.assertEqual(sorted(set(OWN_WAY) - names), [])


if __name__ == "__main__":
    unittest.main()
