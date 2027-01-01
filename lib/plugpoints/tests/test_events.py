"""Events as OSGi's Event Admin: topics with wildcards, handlers published by plug-ins and subscribed while running,
a filter over the event's properties, a failing handler that breaks no one. Made-up plug-ins."""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from plugpoints import EVENT_HANDLER, Event, Events, Plugin, Registry, Service


def made(*plugins: Plugin) -> Registry:
    registry = Registry(lambda: ("first", "second"))
    registry._loaded = True
    for plugin, package in zip(plugins, ("first", "second"), strict=False):
        registry.register(plugin, package)
    return registry


class TopicsTest(unittest.TestCase):
    def test_a_pattern_takes_its_topic_or_those_under_it(self):
        event = Event("app/chat/changed", {"chat": 7})
        self.assertTrue(event.matches("app/chat/changed"))
        self.assertTrue(event.matches("app/chat/*"))
        self.assertTrue(event.matches("app/*"))
        self.assertTrue(event.matches("*"))
        self.assertFalse(event.matches("app/chat"))
        self.assertFalse(event.matches("app/chats/*"))
        self.assertFalse(Event("app/chat").matches("app/chat/*"))  # as OSGi: the topics under it, not itself

    def test_a_malformed_topic_is_refused(self):
        for topic in ("", "app//chat", "/app", "app/", "app chat", "app/*"):
            with self.assertRaises(ValueError, msg=topic):
                Event(topic)
        with self.assertRaises(ValueError):
            Events().subscribe("app/*/changed", print)


class SendTest(unittest.TestCase):
    def test_subscribers_get_what_they_asked_for_until_they_stop(self):
        events, got = Events(), []
        stop = events.subscribe("app/chat/*", got.append)
        events.subscribe(["app/run/ended"], lambda e: got.append(("run", e.properties["run"])))
        self.assertEqual(events.send("app/chat/changed", {"chat": 7}), 1)
        events.send("app/run/ended", {"run": 3})
        events.send("app/other", {})
        stop()
        events.send("app/chat/changed", {"chat": 8})
        self.assertEqual(got, [Event("app/chat/changed", {"chat": 7}), ("run", 3)])

    def test_a_filter_over_the_properties(self):
        events, got = Events(), []
        events.subscribe("app/chat/*", got.append, "(&(what=hidden)(event.topics=app/chat/changed))")
        events.send("app/chat/changed", {"chat": 7, "what": "starred"})
        events.send("app/chat/changed", {"chat": 8, "what": "hidden"})
        self.assertEqual([e.properties["chat"] for e in got], [8])

    def test_the_plugins_handlers_come_first_best_ranking_first(self):
        order = []
        low = Service(lambda e: order.append("low"), properties={"event.topics": "app/*"})
        high = Service(lambda e: order.append("high"), ranking=5, properties={"event.topics": ["app/chat/*"]})
        picky = Service(lambda e: order.append("picky"), properties={"event.topics": "*", "event.filter": "(chat=9)"})
        registry = made(
            Plugin("a", "A", services={EVENT_HANDLER: (low, picky)}), Plugin("b", "B", services={EVENT_HANDLER: high})
        )
        events = Events(registry)
        events.subscribe("*", lambda e: order.append("subscribed"))
        self.assertEqual(events.send("app/chat/changed", {"chat": 7}), 3)
        self.assertEqual(order, ["high", "low", "subscribed"])

    def test_a_failing_handler_breaks_no_one(self):
        events, got = Events(), []

        def broken(event: Event) -> None:
            raise RuntimeError("made-up failure")

        events.subscribe("app/*", broken)
        events.subscribe("app/*", got.append)
        with self.assertLogs("plugpoints", "ERROR") as logged:
            self.assertEqual(events.send("app/chat/changed"), 2)
        self.assertEqual(len(got), 1)
        self.assertIn("app/chat/changed", logged.output[0])

    def test_a_handler_may_stop_while_the_event_is_sent(self):
        events, got = Events(), []
        stop = events.subscribe("app/*", lambda e: stop())
        events.subscribe("app/*", got.append)
        events.send("app/x")
        events.send("app/x")
        self.assertEqual(len(got), 2)


if __name__ == "__main__":
    unittest.main()
