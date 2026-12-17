"""His rules in Mini's planner prompt (AIRA's Plan 5 rules that upstream's prompt does not say)."""

from freefall.brain.prompt import system_prompt


def test_his_rules_are_in_every_acting_prompt():
    for platform in ("macos", "windows", "linux"):
        p = system_prompt(platform=platform, app_client=True, elements=True)
        assert "Never type a password, passcode or one-time code" in p
        assert '"are you human" check' in p
        assert "Before signing in, publishing or pushing anything, ask the user" in p
        assert "Never send, delete, buy, post or submit" in p


def test_guide_mode_does_not_act_so_it_does_not_need_them():
    assert "one-time code" not in system_prompt(platform="macos", guide=True)
