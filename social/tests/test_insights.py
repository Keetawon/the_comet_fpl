from comet_social.insights import _rules, detect, fpl_blank


def evidence():
    rows = [
        dict(
            fixture=i, kickoff_time=f"2026-12-{i:02d}T10:00:00Z", provisional=False, goals_against=1
        )
        for i in range(1, 17)
    ]
    games = [
        dict(
            **r,
            minutes=90,
            was_home=True,
            goals_scored=0,
            assists=0,
            bonus=0,
            defensive_contribution=0,
            expected_goals=0.5,
            points_under_rules_2026_27=2,
        )
        for r in rows[-7:]
    ]
    games[3].update(minutes=0, points_under_rules_2026_27=0)
    player = dict(name="Fox", code=42, position="FWD", ownership=7.0, appearances=games)
    team = dict(
        team_code=22,
        name="Orange",
        form=dict(played=5, xg_n=4, xg=9, gf=2, ga=5, cs=0),
        history=rows,
        players=[player],
    )
    away = dict(team_code=29, name="Blue", form=dict(played=0), history=[], players=[])
    return dict(
        season="2026-27", fixture=17, home=team, away=away, updated_at="2026-12-19T10:00:00Z"
    )


def test_appearances_do_not_count_dnp_and_partial_xg_omitted():
    sample = evidence()
    claims = detect(sample)
    assert claims == detect(sample)
    by = {i["category"]: i for i in claims}
    assert by["clean_sheet_drought"]["sample_size"] == 16
    assert by["attacking_blanks"]["sample_size"] == 6
    assert by["repeated_points"]["sample_size"] == 6
    assert by["player_xg"]["sample_size"] == 5
    assert "under_xg" not in by
    assert len({i["id"] for i in claims}) == len(claims)
    for c in claims:
        assert c["validation"] == "verified_descriptive" and c["relevance"] == sum(
            c["score_components"].values()
        )
        assert len(c["fixture_ids"]) == c["sample_size"]


def test_provisional_is_not_an_established_streak():
    m = evidence()
    m["home"]["history"][-1]["provisional"] = True
    m["home"]["players"][0]["appearances"][-1]["provisional"] = True
    assert not detect(m)


def test_player_thresholds_and_dnp():
    row = evidence()["home"]["players"][0]["appearances"][0]
    rules = _rules()
    assert fpl_blank(row, "FWD", rules)
    assert fpl_blank(dict(row, minutes=0), "FWD", rules) is None
    assert not fpl_blank(dict(row, clean_sheets=1), "DEF", rules)
    assert not fpl_blank(dict(row, defensive_contribution=10, clean_sheets=0), "DEF", rules)
    assert fpl_blank(dict(row, defensive_contribution=10, clean_sheets=0), "MID", rules)
    assert fpl_blank(dict(row, clean_sheets=0, saves=1), "GK", rules) is None
    assert not fpl_blank(dict(row, clean_sheets=0, saves=5, penalties_saved=0), "GK", rules)
