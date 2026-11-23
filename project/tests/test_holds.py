from flightrescue.holds import HoldStore


class FakeClock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def test_two_groups_cannot_claim_the_same_last_seats():
    store = HoldStore()
    store.register_flight("F1", 3)
    assert store.try_hold("A", [("F1", 2)], ttl=45) is not None
    assert store.try_hold("B", [("F1", 2)], ttl=45) is None


def test_multi_leg_hold_is_atomic():
    store = HoldStore()
    store.register_flight("F1", 5)
    store.register_flight("F2", 1)
    assert store.try_hold("A", [("F1", 2), ("F2", 2)], ttl=45) is None
    assert store.free_seats("F1") == 5  # nothing was partially held


def test_expired_hold_frees_seats_and_cannot_commit():
    clock = FakeClock()
    store = HoldStore(clock=clock)
    store.register_flight("F1", 2)
    hold = store.try_hold("A", [("F1", 2)], ttl=45)
    clock.t = 46
    assert store.free_seats("F1") == 2
    assert store.commit(hold) is False
