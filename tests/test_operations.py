from chatserve.operations import format_greeting


def test_format_greeting_is_reusable_without_the_cli():
    assert format_greeting("ChatArch") == "Hello, ChatArch!"
