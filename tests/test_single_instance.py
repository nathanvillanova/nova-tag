from novatag.single_instance import WindowsSingleInstance


def test_non_windows_single_instance_is_a_noop(monkeypatch):
    monkeypatch.setattr("novatag.single_instance.os.name", "posix")
    instance = WindowsSingleInstance.acquire()
    assert instance is not None
    instance.start_listener(lambda: None, __import__("threading").Event())
    instance.close()
