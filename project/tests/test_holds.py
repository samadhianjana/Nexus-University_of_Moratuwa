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


def test_seat_loss_bumps_most_recent_holds_first():
    store = HoldStore()
    store.register_flight("F1", 4)
    first = store.try_hold("A", [("F1", 2)], ttl=45)
    second = store.try_hold("B", [("F1", 2)], ttl=45)
    store.commit(first)
    store.commit(second)
    assert store.lose_seats("F1", 2) == ["B"]
    assert store.free_seats("F1") == 0
    assert store.commit(second) is False  # already released


def test_seat_loss_frees_the_other_legs_of_a_bumped_itinerary():
    store = HoldStore()
    store.register_flight("F1", 2)
    store.register_flight("F2", 2)
    store.try_hold("A", [("F1", 2), ("F2", 2)], ttl=45)
    assert store.lose_seats("F1", 2) == ["A"]
    assert store.free_seats("F2") == 2


def test_seat_loss_within_free_seats_bumps_nobody():
    store = HoldStore()
    store.register_flight("F1", 5)
    store.try_hold("A", [("F1", 2)], ttl=45)
    assert store.lose_seats("F1", 3) == []
