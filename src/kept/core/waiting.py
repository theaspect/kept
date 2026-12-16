"""Waiting for what another thread or process holds (D110): every wait has an end, and the pause between two looks
varies, so waiters that started together do not keep colliding in step."""

import random


def jittered(seconds: float, spread: float = 0.5) -> float:
    """`seconds`, give or take `spread` of it at random: jittered(2.0) is between 1.0 and 3.0."""
    return seconds * random.uniform(1.0 - spread, 1.0 + spread)
