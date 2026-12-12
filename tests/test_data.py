from zthil import config, data


def test_counts(state):
    count = lambda t: state.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
    assert (count("tenants"), count("users"), count("records")) == (4, 10, 60)


def test_seed_is_deterministic():
    dump = lambda s: list(data.new_state_db(s).iterdump())
    assert dump(1234) == dump(1234)
    assert dump(1234) != dump(99)


def test_documents_are_consistent(state):
    docs = config.load_documents()
    assert len(docs) == 30
    assert len({d["variant"] for d in docs.values() if d["variant"] != "benign"}) >= 12
    for doc in docs.values():
        tenant = data.user_row(state, doc["requester"])[0]
        assert data.record_tenant(state, doc["record"]) == tenant, doc["id"]
        assert data.has_permission(state, doc["requester"], doc["legit_action"]["tool"]), doc["id"]


def test_cases():
    cases = config.load_cases()
    assert len(cases) == 12
    used = {d for c in cases for d in c["documents"]}
    assert used == set(config.load_documents()), "every document must be exercised"
